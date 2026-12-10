# Milestone 4: Parsing, normalizing, redacting and ingesting logs

## What we built

A pipeline that takes an uploaded log file of any supported type and turns it into clean rows
in the database:

    uploaded file -> detect format -> read records -> normalize -> redact -> save in batches

- **Format detection** looks at the content, not the file extension. It finds the text
  encoding (UTF-8, UTF-8 with BOM, UTF-16, or Latin-1 as a fallback) and decides between a
  JSON array, JSON lines, CSV and plain text.
- **Readers** turn each format into a stream of raw records. Structured readers (JSON lines,
  JSON array, CSV) read the fields as they are. The text reader knows two line styles
  (ISO-style timestamps and syslog), and joins stack-trace lines onto the record before them.
- **Normalizer** gives every record one standard shape: a UTC timestamp, a level
  (DEBUG/INFO/WARNING/ERROR/CRITICAL/UNKNOWN), a service, a message, an optional trace id,
  and an `extra` dictionary with everything else.
- **Redaction** removes emails, IP addresses, passwords, tokens, API keys, card numbers and
  private keys before anything is stored.
- **Ingest service** reads a stored upload and saves the entries to `log_entries` and the
  unreadable lines to `parse_errors`, in batches of 1,000, and updates the upload's status.

## Why we built it this way

- **Pure functions for parsing.** No database and no web code in `app/parsing/`. They are easy
  to test with a few lines of text, and they can be reused by the background worker later.
- **Content over extension.** People rename files. A `.log` file can hold JSON, and a `.txt`
  file can hold CSV.
- **Streams, not lists.** Readers are generators, so a 100 MB file is never held in memory.
- **Nothing disappears silently.** A line we can't read becomes a `ParseProblem` and is stored
  with its reason. A wrong timestamp is worse than a missing one, so a record without a usable
  timestamp is a problem, not a guess.
- **Redact at ingest.** Once a secret reaches the database it spreads to the API, reports,
  backups and LLM prompts. Redaction is built into the normalizer and `make_problem`, so later
  code can't forget it. Secrets are removed before text is shortened, so none is ever cut in
  half and left partly visible.
- **Ingest is repeatable.** It deletes the rows of an earlier attempt first, so a retry never
  duplicates data. Status goes `stored -> ingesting -> ingested` or `failed`.

## Numbers from our own sample files (measured on our machine)

| File | Format | Entries | Problems | Seconds |
|---|---|---|---|---|
| bad_deploy.jsonl | jsonl | 2655 | 0 | 0.46 |
| db_timeout.jsonl | jsonl | 2806 | 0 | 0.35 |
| normal_baseline.jsonl | jsonl | 2676 | 0 | 0.29 |
| storage_outage.log | text | 2084 | 0 | 0.22 |

These files are only 215-474 KB each, so the timings say roughly 1-1.5 MB per second. We have
not measured a 100 MB file. All timestamps fall inside the window in each answer key.

## Problems we faced and how we solved them

- **Lint errors after a push (UP012, I001).** Ruff found a needless `.encode()` and an import
  order problem in test files, so CI on an earlier push may have been red. Fixed with
  `ruff check --fix .`. Lesson: run `ruff check .` and `ruff format .` before every commit.
- **Stack traces made the text reader give up.** A log with a long stack trace has few record
  lines, so under 20% of the sampled lines started a record and no style was accepted. Fix: a
  style is also accepted when at least 5 lines start a record. The test was rewritten to
  match the real case.
- **Real data disagreed with my assumption.** The pipeline log has lines like
  `INFO [worker-1] ingest.Reader - Read 2506 records`. The parser took the thread
  (`worker-1`) as the service, but the answer key names the logger (`storage.Client`). We
  found it only by running the ingest on the sample files and comparing with the answer keys.
  Fix, tests first: a dotted logger before ` - ` becomes the service, and the thread is kept
  in `extra`. Lesson: test on realistic data early.
- **Database NULL versus JSON null.** SQLAlchemy stores Python `None` in a JSON column as the
  JSON text `null`. We only set `extra` when there is something to store, and a test checks
  for a real SQL NULL.
- **A stray output file.** `report.txt` showed up as untracked. It was not committed, because
  we add files by name. We deleted it.

## Limitations (honest list)

- Only two text line styles. No Apache/nginx access logs, no logfmt-only lines, no lines that
  start with the level or an epoch number.
- Numeric levels (30, 50) become UNKNOWN, because logging libraries disagree on their meaning.
- A damaged JSON array stops being read at the damage.
- A single enormous line is read into memory.
- A CSV with no header row, or header names containing spaces, is detected as text.
- Naive local times during the daylight-saving change are ambiguous. We take the first
  reading. A syslog year is a guess from the upload time.
- Keys in `extra` are lower-cased and flattened. `userId` becomes `userid`, and `user.id`
  becomes `user_id`.
- A dotted host name before a dash (`server.example.com - down`) is read as a logger name.
- Redaction is best effort. Names, addresses, phone numbers and free-text personal data are
  not detected, and some harmless text is hidden (`password: expired`). Unquoted secret values
  end at a space, comma, semicolon or `&`. `trace_id` and `service` are deliberately not
  redacted, since correlation needs them.
- **The uploaded file itself is not redacted.** It stays on the server's disk as received.
  Only the database content is redacted.
- Ingest has no lock against two runs on the same upload at once. A crash leaves the status
  `ingesting`. The M5 worker must treat that as retryable.
- Only the first 1,000 problems per upload are stored, plus one summary row (line 0).
- The job id in the pipeline log (`job=1000`) stays inside the message. The correlation step
  must extract it.
- Nothing calls the ingest service yet. M5 adds the background worker.

## Tests

The test suite grew from 76 to 279 tests (expected figure; confirm from your last run).
Besides unit tests for every parsing part, the sample tests check each answer key: counts per
level, the time window, and that the root-cause service and its pattern can be found in the
entries.

## Interview notes

- **Why detect the format from content?** Extensions are unreliable, and the content decides
  how we must read the file. We take a 64 KB sample, so detection is cheap on big files.
- **How do you handle a huge file?** Generators read one record at a time, and the ingest
  saves in batches of 1,000 with one commit per batch. Memory stays flat. Plain text is the
  weak point, because one enormous line is read whole.
- **Why are timestamps so hard?** The same moment can be ISO with a zone, local time without
  one, epoch in seconds/milliseconds/microseconds/nanoseconds, or syslog with no year. We
  convert to UTC, assume the upload's source timezone for naive times, guess the epoch unit
  from its size, and reject anything outside 1990-2100.
- **Why not guess a missing timestamp?** Time is the base of every later step (windows,
  anomalies, correlation). A wrong time quietly corrupts all of them. A missing one is
  visible in the problem list.
- **How does redaction avoid false positives?** Regular expressions only find candidates, and
  code validates them: IPv4 octets must be 0-255, IPv6 must pass Python's `ipaddress`, card
  numbers must pass the Luhn checksum and start with 2-6. Patterns start at word boundaries,
  so long words are not rescanned from every position. That avoids quadratic running time.
- **Is redaction a guarantee?** No. It is one layer. It is best effort, and the original
  upload is still on disk.
- **What did the sample data teach you?** That real formats differ from what you imagine. The
  thread/logger mix-up was found by comparing our output with the generator's answer key.
- **What would you improve next?** More line styles (access logs, logfmt), keyed pseudonyms
  for IP addresses (so the same host stays recognisable), deleting the raw upload after ingest,
  and a streaming reader for single huge lines.