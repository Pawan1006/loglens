# M14: Frontend polish, delete uploads, scale test, a second log type

## What we did

1. **Made the frontend look good.** A real design (colours, spacing, dark and light mode, a logo, a first screen that explains what LogLens does), clearer incident cards with score bars, and a blue progress bar.
2. **Added "Delete this upload".** A person can remove an upload and everything made from it.
3. **Measured how big a log LogLens can handle** on a normal 8 GB laptop, with real numbers.
4. **Tested a second kind of log** (Linux syslog, not a web shop), found that LogLens did not understand it, and fixed that.

## How it works, in simple words

**Design.** All colours, spacing and shapes live in one place (`index.css`) as named values, such as the accent colour. Every component uses those names, so the look stays consistent. Dark mode follows the computer's setting. Nothing is loaded from the internet (no fonts, no CDNs), so it works offline. Status is never shown by colour alone: the text always says it too.

**Delete.** `DELETE /api/v1/uploads/{id}` returns `204` when it works.
- If an analysis of that upload is queued or running, it answers `409 UPLOAD_BUSY`, so we never delete data under a running job.
- The database does the cleanup: every table that depends on an upload has `ON DELETE CASCADE`, so deleting the upload row removes jobs, entries, templates, windows, anomalies, clusters, incidents, hypotheses and explanations in one transaction.
- After the database commit, the stored file (and any report file) is removed. If a file cannot be removed, we log it and still report success, because the data is already gone from the database.
- In the browser, delete asks a second time ("Delete this upload permanently?") before doing anything.

**Scale test.** `backend/scripts/measure_scale.py` makes a throwaway database in the temp folder, then runs the real pipeline stages one by one, printing time and memory for each. Memory comes from Windows' own counters, so no extra package is needed. Your real data is never touched.

**Second log type.** `datasets/generator/syslog_logs.py` makes an invented Linux log with one incident: the database host runs out of disk, then the web servers return 502 errors, then the app servers time out. The right root cause is known (`postgres` on `db01`).

## Measured results (one run each, on the 8 GB test machine)

| | 165,082 lines (26.2 MB) | 496,940 lines (78.9 MB) |
|---|---|---|
| parsing | 44.2 s | 140.0 s |
| templates | 14.1 s | 50.9 s |
| features | 3.3 s | 10.2 s |
| pipeline total | 62.8 s | 203.8 s |
| peak memory of the process | 181 MB | 196 MB |
| database size (with WAL) | 37 MB | 102 MB |

- Time grows about in step with file size (3x the size gave 3.25x the time).
- Memory barely grows, so RAM is not the limit at this size.
- The database is about 1.3 times the size of the log.
- A 100 MB file would take roughly 4 to 4.5 minutes. This is a straight-line estimate, not a measurement.

## Problems we hit and how we fixed them

1. **The "Deleting..." button never finished.** The backend had already answered `204` in 18 ms and the record was gone. We ruled out the backend (curl worked), the Vite proxy (curl through port 5173 worked) and a browser extension (a private window behaved the same). The browser console finally showed: "Encountered two children with the same key, `2`". In `App.tsx`, two sibling elements both used `key={upload.id}`. React cannot remove the right element when keys clash, so the old card stayed on screen. The fix was unique keys (`summary-<id>` and `analyze-<id>`). Lesson: read the console first, and keys must be unique among siblings, not just per component.
2. **Syslog was not understood** (details below).
3. **CI problems.** A formatting and lint failure in M13 (Ruff `ISC004` and unformatted files) went red, and the new measurement script failed Ruff `BLE001` (catching a bare `Exception`). We now catch only `JobError`. Lesson: check CI after every push, and run `ruff check .` and `ruff format --check .` on every new file.

## What the syslog test found

Before the fix, both timestamp styles were read, but badly:

- **ISO style** (`2026-03-01T10:00:00+00:00 db01 postgres[9906]: ...`): host, program and process id ended up inside the message. Service was `unknown` (one service in total), levels were unknown, and host names split the templates (175 instead of about 97). The incident time was found, but not where it happened.
- **Classic style** (`Mar  1 10:00:00 db01 postgres[9906]: ...`): the program became the service, but the level was never read from the message, so `ERROR:` lines were not counted as errors.
- In both, no error clusters were created.

The fix, in `text_logs.py`:
- A level word at the start of a syslog message (`ERROR:`, `[error]`) is now read in both styles. `PANIC` was added to the known levels.
- For ISO lines, `host program[pid]: message` is read as syslog only when the process id in square brackets is present, so an ordinary line like `Retry attempt: 3` is not misread.

After the fix, the incident was found at 11:10 to 11:22 UTC (the real window), with high severity and `postgres` as the top hypothesis (medium confidence).

## Limitations

- **Time, not memory, is the limit.** A large file can sit on "parsing" for minutes because progress only moves between stages.
- **The scale numbers come from synthetic logs** with few distinct messages (15 templates in the shop logs). Real, messier logs can cost more, especially in clustering. Not tested.
- **One run each**, so the numbers are indicative, not exact. Upload transfer time and browser polling were not measured.
- **Delete:** there is a tiny race between the busy check and the delete; file removal failures are only logged; there is no undo and no login.
- **Delete UI:** focus is not restored after Cancel; the backend's refusal is shown rather than disabling the button.
- **Syslog:** the service is the program name, so the same program on several hosts merges (the host is kept as an extra field). Classic syslog has no year, so it is guessed from the upload time (this year or last). ISO syslog lines without a process id keep the old behaviour. nginx access-log 5xx lines have no level, so only error lines count as errors.
- **False alarms:** the syslog test also gave a low-severity incident (one window, `app-worker`, 10:40 UTC) in normal traffic. Normal logs produce a few flagged windows. The false-alarm rate is not measured systematically.
- The incident title hides the time range inside the title, and score bars assume a score between 0 and 1.

## Interview notes

- **Why a database cascade for delete?** One place enforces it, so new tables cannot be forgotten, and it is a single transaction (all or nothing).
- **Why `409` while a job runs?** Deleting under a running job would leave the job writing rows for an upload that no longer exists.
- **Why a two-step delete in the UI?** It is permanent and there is no undo.
- **Why measure instead of guess a limit?** The limit comes from data (time grows with size, memory stays flat), and we say honestly what was not measured.
- **Why not install `psutil`?** One less dependency. Windows already exposes the same numbers.
- **What did the stuck button teach us?** The symptom was in the UI, the cause was a React rule. The browser console had the answer, and we ruled out the backend and proxy with curl first.
- **Why test a second log type?** To check that LogLens is general. It was not: syslog needed real fixes, and we kept the fix narrow (require the process id) to avoid breaking other logs.