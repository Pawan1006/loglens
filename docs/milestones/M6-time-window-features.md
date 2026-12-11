# Milestone 6: Time-window features

## What this milestone does (in simple words)

Anomaly detection needs numbers, not raw log lines. This milestone turns the stored log entries into a table of counts: for every service and every time window (60 seconds by default), how many entries it wrote, how many were errors, how many were warnings, and how many different trace ids appeared.

Example: "`orders-api`, 10:06:00 to 10:06:59: 28 entries, 10 errors, 0 warnings."

The anomaly detector in M7 will read only this table. It never has to look at the raw logs.

## How it works

1. **Counting is pure code** (`app/features/windows.py`). It takes a list of small observations (time, service, level, trace id) and returns window statistics. It doesn't touch the database, so it is easy to test.
2. **Windows align to the UTC clock.** A window starts at an exact multiple of its size since the 1970 epoch, using whole-number arithmetic (no floating-point rounding). The same log always gives the same windows.
3. **Silent windows are written as zeros.** If a service logs nothing for a minute, that minute still gets a row with 0 entries. A service going quiet is often the sign of a failure, so it must be visible. Zero-filling covers the whole time range of the upload, for every service.
4. **Saving** (`app/services/features.py`). Entries are read from the database in chunks of 10,000, counted, and the resulting rows are written in one transaction. Either every window is saved or none. Windows saved earlier for the same job are replaced.
5. **A new worker stage, `features`,** runs after `parsing`. The window size comes from the job's `parameters`. The value actually used is written back to the job, so the result can be reproduced.
6. **The API.** `POST /api/v1/uploads/{id}/analyze` accepts an optional body `{"window_seconds": 30}` (1 to 3600). Without a body, the default of 60 is used. The job response now includes `parameters`.

## Why we chose this

| Decision | Reason |
|---|---|
| Pure counting function, separate from the database | Easy to test with small hand-made examples |
| Integer arithmetic for window starts | No floating-point surprises at boundaries |
| Zero rows for silent windows | A service that goes quiet is a signal, and gaps would hide it |
| One transaction for all windows | No half-written results if something fails |
| Limit of 500,000 window rows | Protects memory (8 GB machine). A readable error asks for a larger window |
| Window size validated twice (API and worker) | Job parameters come from the database, so they are not trusted blindly |
| Record the used parameters on the job | Reproducibility: you can tell exactly how a result was made |

## What we checked on real data

We ran the pipeline on the four sample logs with a dev tool (`python -m scripts.window_report`), and then turned the numbers we saw into permanent tests (`tests/test_window_samples.py`).

- **Nothing is lost or counted twice.** For every file, the total of the windows equals the entries ingested (2655, 2806, 2676, 2084). Error and warning totals also match the earlier ingest report (41/9, 250/157, 4/8, 113/146).
- **The incident stands out for the root-cause service.** It has zero errors before the incident and many during it: `orders-api` 0 to 18 (bad_deploy), `postgres-proxy` 0 to 79 (db_timeout), `storage.Client` 0 to 34 (storage_outage). Warnings jump too (116 for `postgres-proxy`, 131 for `storage.Client`).
- **A quiet service shows as a drop.** In db_timeout, `payments` goes from 17.0 to 4.0 entries per window.
- **The quiet log is not error-free.** `normal_baseline` has 4 errors, at most 2 in one window. A detector must not flag that.

## Important finding: counts alone do not find the root cause

Downstream services copy the failure. `api-gateway` has the same 18 errors as `orders-api` in bad_deploy, and the same 79 errors (and the same peak) as `postgres-proxy` in db_timeout. In storage_outage, `ingest.Writer` and `scheduler.Scheduler` tie with `storage.Client` on errors.

So the "which service has the most errors" shortcut is not enough. Root-cause ranking (M10) must also use timing (who failed first: in db_timeout `orders-api` peaks one minute before the others), message patterns (M8) and traces.

## Problems we faced and how we solved them

| Problem | Cause | Solution |
|---|---|---|
| `No module named 'fastapi'` and `ruff` not found | The terminal had no `(.venv)` prefix, so the wrong Python was used | Activate with `.\.venv\Scripts\Activate.ps1`. Check with `python -c "import sys, fastapi; print(sys.executable)"` |
| Wrong assumption about the data | We guessed that storage_outage might show silent services | The real report showed no such drop there. Only `payments` in db_timeout drops. We wrote only what the data showed |
| Hard to know if windows are right | Unit tests only prove the code does what we meant | A report on real samples, with a cross-check of totals against the ingest report |

## Limitations

- If a job for the upload is already queued or running, a new analyze request returns that job and ignores its options.
- All windows of a job are built in memory (up to 500,000 rows). The trace-id sets also use memory.
- One window size per job.
- Windows align to the UTC clock, so the first and last windows of an upload are usually partial.
- Zero-filling uses the global time range, so a service that starts late shows leading zeros.
- `new_template_count` stays 0 until message templates exist (M8).
- The checks cover three incident samples and one quiet sample. They show that the features carry the signal, not that a detector will find it. All data is synthetic. Public logs come later.

## Files added or changed

- `backend/app/features/windows.py`: counting rules, limits, `build_windows`
- `backend/app/services/features.py`: read entries in chunks, save windows
- `backend/app/services/worker.py`: `features_stage`, new pipeline order
- `backend/app/api/jobs.py`: optional `window_seconds`, `parameters` in the response
- `backend/scripts/window_report.py`: dev tool for checking windows on samples
- Tests: `test_windows.py`, `test_features_service.py`, `test_features_stage.py`, `test_analyze_parameters.py`, `test_window_samples.py`

## Interview notes

- **What is a time-window feature, and why use it?** It's a count per service per fixed time slice. It turns thousands of text lines into a small numeric table that statistical methods can handle, and it makes a trend easy to see.
- **Why zero-fill silent windows?** A service that stops logging looks like "no data", but it's often the failure itself. Without zero rows, a detector can't see it.
- **Why integer arithmetic for window boundaries?** Floating-point rounding can put an entry in the wrong window. Integers make the result exact and repeatable.
- **How do you handle large inputs?** Read from the database in chunks, keep only small records in memory, cap the number of windows, and fail with a readable message instead of running out of memory.
- **Why store the parameters on the job?** So a result can be reproduced and explained: "this analysis used 60-second windows."
- **How did you validate it?** By the cross-check that totals in windows equal totals at ingest, and by tests built from real output on data with a known incident.
- **What did the data teach you?** Error counts alone don't identify a root cause, because failures propagate to dependent services. A ranking needs timing and message patterns too.
- **Honest limits:** Synthetic data,