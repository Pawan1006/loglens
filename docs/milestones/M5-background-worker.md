# Milestone 5: The background worker and job API

## What we built

Analysis can take a minute or more on a large file, so a web request must not wait for it.
Now an upload is analyzed in the background:

    POST /uploads/{id}/analyze  ->  a job is queued (202 Accepted)
    the worker thread claims the job, runs the pipeline stages, records progress
    GET /jobs/{id}              ->  status, stage, progress, readable error message

- **Job service** (`services/jobs.py`): create a job, claim the next one, record progress,
  complete, fail, and rescue jobs left "running" by a crash.
- **Worker** (`services/worker.py`): a background thread that loops over the queue. The real
  logic is in plain functions (`process_next_job`, `run_pipeline`), so tests run a job without
  any thread.
- **Pipeline stages:** a list of `(name, function)`. Today it holds one stage, `parsing`,
  which calls the ingest service from Milestone 4. Later milestones add their stages to the
  same list.
- **App wiring:** the worker starts and stops with the server (a FastAPI lifespan). The
  setting `LOGLENS_RUN_WORKER=false` turns it off, and `create_app(start_worker=False)` is what
  tests use.
- **Endpoints:** `POST /api/v1/uploads/{id}/analyze`, `GET /api/v1/jobs/{id}`,
  `GET /api/v1/uploads/{id}/jobs`.
- **Safe file lookup:** `resolve_stored_path` turns the stored relative path into a real path
  and refuses anything outside the data folder.

## Why we built it this way

- **The database is the queue.** A job is a row in `analysis_jobs`. Waiting jobs survive a
  restart, and we need no Redis, Celery or extra service, which fits an 8 GB laptop and a
  zero budget.
- **One worker thread inside the server.** It is the simplest thing that works. The cost is
  that a server crash also stops the worker. Jobs left "running" are marked failed at the next
  start, with a clear message.
- **Atomic claim.** The worker takes a job with one `UPDATE ... WHERE id = ? AND status =
  'queued'`. If two workers ever raced for the same job, exactly one would win. We have one
  worker today, but a second one later would not break this.
- **No automatic retry of interrupted jobs.** A job that crashes the server every time would
  otherwise loop forever. The user runs it again with one click. Ingest is safe to repeat,
  because it deletes the rows of an earlier attempt first.
- **Two kinds of errors.** Expected problems (file missing, no readable entries, unsupported
  format) become plain-language messages for the user. Unexpected errors (a bug) are logged
  with the full traceback for us, and the user only sees a generic message. Raw exceptions can
  contain file paths and other internal details.
- **One session per thread.** SQLAlchemy sessions are not thread-safe, so the worker opens a
  new session for each job.
- **`202 Accepted`** is the honest answer for queued work: the request was taken, not
  finished. Asking for analysis twice returns the same active job, so a double click does no
  harm.
- **Two off-switches for the worker.** A test that started the worker would have run against
  the real database and could have failed the real running jobs. Reading `conftest.py` and the
  upload tests first showed this risk before any code was written.

## Problems and pitfalls (and how we handled them)

- No errors were reported while building this milestone. The pitfalls below were found by
  design review and are covered by tests.
- **Tests starting a real worker.** `create_app()` now starts a thread. Every test that enters
  the app with the worker on would touch the real database. Fix: the `start_worker` flag, and a
  one-line change in the upload API tests.
- **JSON null versus SQL NULL** (again): `parameters` is only set when there are parameters.
- **A race between "look" and "take".** Looking for the oldest queued job and then updating it
  is not atomic. The conditional UPDATE closes that gap.
- **A late progress update on a finished job.** Progress changes only while the job is
  running, so a finished job can never go back to 40%.
- **A stray `--workers` option.** Several server processes would each start a worker, and a
  restarting one would fail jobs another is running. This is a documented limitation.

## Tests

M5 added 41 tests (job service 12, worker 13, API and lifespan 10, end-to-end 6). The expected
total is 320 (confirm from your last run). The end-to-end tests upload each of the four sample
files through the API, let the real worker finish, and check the stored rows against the numbers
in the answer keys. Another test checks that a file without readable entries fails with a
readable message, and one checks that analyzing again does not double the rows.

## Limitations (honest list)

- Run the server as **one process**. Do not use `uvicorn --workers N`.
- No progress inside a stage: parsing a big file shows 0% until it finishes.
- A stop request cannot interrupt a running ingest. It waits for the job, up to 10 seconds.
  After that the job stays "running" and is failed at the next start.
- Jobs run one at a time, oldest first. No priorities, no cancel, no retry count.
- "One active job per upload" is checked in code, not enforced by the database.
- No authentication: anyone who can reach the server can queue jobs.
- The server fails at startup if the database was not migrated (`alembic upgrade head`).
- The manual run on the real server (upload a sample, analyze it, count the rows) was
  postponed. The end-to-end tests cover the same path.

## Interview notes

- **Why a database queue and not Celery or Redis?** At our scale (one machine, one worker,
  low volume) a table is enough. It survives restarts, needs no extra service, and is easy to
  inspect with SQL. The price is polling and one worker. If we outgrew it, the job functions
  would move to a real queue without changing the pipeline stages.
- **How do you stop two workers from taking the same job?** The claim is a single conditional
  UPDATE. The database applies it atomically, so only one caller sees one changed row.
- **What happens when the server crashes mid-job?** The job stays "running". At the next
  start, the worker marks it failed with an explanatory message. We chose not to retry
  automatically, so a job that kills the server can't loop forever.
- **How do you report errors to the user without leaking internals?** Expected errors carry a
  message we wrote. Unexpected ones are logged with the traceback, and the job gets a generic
  message.
- **Why is the pipeline a list of stages?** Each later milestone adds a stage. The worker loop,
  the progress calculation and the error handling stay the same.
- **Why threads and not asyncio?** The work is blocking (disk, SQLite, CPU-bound parsing). A
  thread keeps it away from the request handlers. For heavier CPU work a separate process would
  be the next step.
- **How did you test a background thread?** The logic lives in plain functions that tests call
  directly. A few thread tests wait for a condition with a timeout. The end-to-end tests run
  everything for real and poll the job endpoint, as a client would.
- **What would you improve next?** Progress inside long stages, a unique database rule for
  "one active job per upload", a cancel endpoint, and a separate worker process if the load
  grows.