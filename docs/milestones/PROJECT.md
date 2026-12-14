# LogLens — Intelligent Log Anomaly Detection and Root Cause Analysis

LogLens is a web platform: you upload a log, it finds the unusual periods, groups the error
messages, links related signals into incidents and ranks possible causes with the evidence.
It runs on one machine with free and open-source tools only (zero budget). It works without
any language model; a local model can optionally add a written explanation.

Built by a team of two beginners, with Claude as architect and mentor, one small step at a
time. Every milestone has its own document in `docs/milestones/`.

## What it does, step by step

1. Upload a log (LOG, TXT, JSON, JSON Lines or CSV). The format is detected from the content.
2. Parse and normalize. Every line becomes one standard record: time (in UTC), level,
   service, message, trace id. Secrets are removed before anything is stored: emails,
   IPs, tokens, cards, credentials and private keys are replaced by markers such as `[EMAIL]`.
3. Template mining. Messages that differ only in numbers or ids are reduced to one template.
4. Error clustering. The templates of warnings and errors are grouped by their words
   (TF-IDF and agglomerative clustering, cosine distance).
5. Features. For every service and every time window: how many entries, how many errors,
   how many warnings.
6. Anomaly detection. Windows that differ from their own baseline are flagged.
7. Correlation. Anomalies that are close in time become incidents.
8. Ranking. For each incident, possible causes are ranked with the evidence behind each. The
   result is always shown as a hypothesis, never as a proven cause.
9. Optional explanation from a local model (Ollama). It is labelled with the model name and
   "may be wrong", and the prompt itself is never stored (only its hash).
10. A dashboard (timeline, incidents, evidence) and downloadable reports (Markdown and HTML).

## How it is built

- Backend: Python, FastAPI, SQLAlchemy 2.0, Alembic, SQLite (WAL mode). One background worker
  runs the stages in order and records the progress.
- Frontend: React 19, TypeScript, Vite, with light and dark themes.
- Quality: pytest and Vitest tests, Ruff for style, and a CI pipeline with three jobs
  (backend, frontend, and a Docker smoke test).
- Running it: `docker compose up`, or the two dev servers (see the README).

## Decisions that matter

- Privacy first. Redaction happens before storage. The API never exposes stored server paths.
  Reports are sent with `Cache-Control: no-store`, and the HTML report never runs scripts.
- No accounts. A visitor gets an anonymous session cookie. Only a hash of the session secret is
  stored. Another visitor's data looks like "not found", never "forbidden". Limits per visitor:
  20 uploads and 2 active jobs.
- Works without an LLM. The language model only rephrases evidence that is already computed.
- Licences were checked before using any data or model. The Llama model is never bundled; the
  interface shows "Built with Llama" when it is used, and the model name is a setting.
- Public test data (Loghub) is used only privately and cited. See M17.

## How well it works (measured)

Speed, on an 8 GB machine without a GPU (M14): 165,082 lines (26.2 MB) in about 63 seconds
and 496,940 lines (78.9 MB) in about 204 seconds. In M17, a real 500,000-line log took 95 to
188 seconds.

On real logs (M17, see that document for every number):

- It could not read the real formats at first; three real gaps were found and fixed.
- On the BGL supercomputer log, LogLens caught 99% of the windows that contain an alert, but a
  one-line rule ("any window with an error line") scored higher on F1 (0.93 against 0.63),
  because the volume signal adds many flags that have no alert.
- On OpenStack it found none of the four injected anomalies. They are slightly wrong event
  sequences on a single VM, which rate-based detection cannot see.
- On the calm OpenStack logs, the incidents I read were real error events (Python tracebacks).

Root-cause ranking was only checked on my own generated logs. No public dataset I used has
root-cause labels, so its real-world accuracy is unknown.

## Known limits

- Progress inside a stage is coarse: a long stage shows no movement until it ends.
- Detection looks at rates per window. It cannot see anomalies that are only a changed order of
  normal events.
- Logs with no level words (like SSH) get no error clusters, so only volume can raise an alarm.
- Thresholds, such as the 0.5 clustering distance, are untuned starting values.
- Docker was verified only by CI, not on my own machine.
- One worker and SQLite are enough for one machine, not for many users.
- Incident quality on Apache and SSH was not checked by hand.
- The Apache log produced 1,149 incidents; that may be too many for a person to read.

## Ideas for later

- A per-instance sequence signal for cases like OpenStack.
- Inferring the level from the message when the log has none.
- Fault injection into a real application, to get true root-cause labels.
- Cookie renewal on use, automatic clean-up of old uploads, limits as settings.
- Reading a sample of real incidents by hand for the Apache and SSH logs.

## Licence

No licence has been chosen yet; the repository is private.

## Credits and citations

- Loghub datasets: Jieming Zhu, Shilin He, Pinjia He, Jinyang Liu, Michael R. Lyu. "Loghub: A
  Large Collection of System Log Datasets for AI-driven Log Analytics." ISSRE 2023.
  https://github.com/logpai/loghub
- BGL: Adam J. Oliner and Jon Stearley. "What Supercomputers Say: A Study of Five System
  Logs." DSN 2007.

## Interview notes

- What is it: a log analyzer that finds unusual periods, groups errors, links signals into
  incidents and ranks hypotheses with evidence, without needing an LLM.
- Why that design: every stage is small and testable, results are explainable, and the model is
  optional so the tool works offline and for free.
- The most important lesson: tests on data I generated myself were not enough. Real logs found
  three bugs in one afternoon, and gave a mixed but honest result.
- What I would improve: sequence-based detection, level inference, and a test with a known
  injected root cause.
- What I am careful about: privacy, honesty about limits, and never tuning on test data.