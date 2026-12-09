"""Simulates a second fictional system: a batch data pipeline.

The scheduler starts "jobs". Each job reads a chunk of data (a partition),
parses it, and saves the result to a storage service.

This system deliberately logs differently from the web shop:
  - The logs are plain text (generate.py writes them), not JSON.
  - There is no "service" field. The logger name (for example ingest.Writer)
    plays that role.
  - There is no trace_id. The only link between lines of the same job is the
    job number written inside the message text.
  - Timestamps are written without a timezone.

Like the shop simulator, everything uses a seeded random number generator
("rng"), so the same seed always gives exactly the same logs.
"""

import random
from datetime import datetime, timedelta

from incidents import Incident

# One log entry is a plain dictionary with these keys:
#   timestamp, level, service (the logger name), message, thread
LogEntry = dict

# ---------------------------------------------------------------------------
# Settings for the fake system
# ---------------------------------------------------------------------------

PARTITIONS = 32

# Healthy systems are never perfectly quiet. These are the normal background problems.
PARSE_REJECT_CHANCE = 0.03  # 3% of jobs find a few malformed records
SLOW_UPLOAD_CHANCE = 0.005  # 0.5% of uploads are slow
READ_FAILURE_CHANCE = 0.003  # 0.3% of jobs cannot read their partition and are skipped

# During an incident a failing upload is tried 3 times, 1.5 seconds apart.
UPLOAD_ATTEMPTS = 3
UPLOAD_ATTEMPT_PAUSE_MS = 1500


# ---------------------------------------------------------------------------
# Small helper functions
# ---------------------------------------------------------------------------


def make_entry(
    timestamp: datetime, level: str, logger_name: str, message: str, thread: str
) -> LogEntry:
    """Create one log entry. The logger name is stored under the key "service"."""
    return {
        "timestamp": timestamp,
        "level": level,
        "service": logger_name,
        "message": message,
        "thread": thread,
    }


def random_delay(rng: random.Random, low_ms: int, high_ms: int) -> timedelta:
    """A random short pause."""
    return timedelta(milliseconds=rng.randint(low_ms, high_ms))


def upload_entries(
    rng: random.Random,
    now: datetime,
    job_id: int,
    size_kb: int,
    thread: str,
    incident: Incident | None = None,
) -> tuple[list[LogEntry], int, bool]:
    """Create the log lines for uploading a batch to storage.

    Returns three things:
      - the log entries
      - how long the upload took (in milliseconds)
      - whether the upload failed
    """
    # During an incident the storage service is in trouble.
    if incident is not None and incident.is_active(now):
        if rng.random() < incident.failure_chance:
            # The upload fails. The client tries 3 times and then gives up.
            entries = []
            for attempt in range(1, UPLOAD_ATTEMPTS + 1):
                attempt_time = now + timedelta(milliseconds=(attempt - 1) * UPLOAD_ATTEMPT_PAUSE_MS)
                message = (
                    f"Upload attempt {attempt} of {UPLOAD_ATTEMPTS} failed: "
                    f"connection reset by peer (job={job_id})"
                )
                entries.append(make_entry(attempt_time, "WARN", "storage.Client", message, thread))

            total_ms = UPLOAD_ATTEMPTS * UPLOAD_ATTEMPT_PAUSE_MS
            gave_up_at = now + timedelta(milliseconds=total_ms)
            message = (
                f"Upload failed after {UPLOAD_ATTEMPTS} attempts: "
                f"storage endpoint unreachable (bucket=data-lake, job={job_id})"
            )
            entries.append(make_entry(gave_up_at, "ERROR", "storage.Client", message, thread))
            return entries, total_ms, True

        # The upload works, but it is very slow.
        duration_ms = rng.randint(800, 3000)
        message = f"Slow upload: {duration_ms} ms (bucket=data-lake, job={job_id})"
        entry = make_entry(now, "WARN", "storage.Client", message, thread)
        return [entry], duration_ms, False

    # Normal behaviour: usually fast, rarely slow.
    if rng.random() < SLOW_UPLOAD_CHANCE:
        duration_ms = rng.randint(500, 900)
        message = f"Slow upload: {duration_ms} ms (bucket=data-lake, job={job_id})"
        entry = make_entry(now, "WARN", "storage.Client", message, thread)
        return [entry], duration_ms, False

    duration_ms = rng.randint(20, 200)
    message = f"Uploaded {size_kb} KB to bucket data-lake in {duration_ms} ms (job={job_id})"
    entry = make_entry(now, "INFO", "storage.Client", message, thread)
    return [entry], duration_ms, False


# ---------------------------------------------------------------------------
# One job
# ---------------------------------------------------------------------------


def simulate_job(
    rng: random.Random, start: datetime, job_id: int, incident: Incident | None = None
) -> list[LogEntry]:
    """One pipeline job. Touches: scheduler, reader, parser, writer, storage client."""
    thread = f"worker-{rng.randint(1, 4)}"
    scheduler_thread = "scheduler-1"
    partition = rng.randint(1, PARTITIONS)
    records = rng.randint(500, 5000)
    entries = []

    # 1. The scheduler starts the job.
    now = start
    message = f"Job {job_id} started (partition={partition})"
    entries.append(make_entry(now, "INFO", "scheduler.Scheduler", message, scheduler_thread))

    # 2. The reader reads the partition. Rarely this fails, and the job is skipped.
    now += random_delay(rng, 5, 30)
    if rng.random() < READ_FAILURE_CHANCE:
        message = f"Failed to read partition {partition}: read timed out (job={job_id})"
        entries.append(make_entry(now, "ERROR", "ingest.Reader", message, thread))
        now += random_delay(rng, 2, 10)
        message = f"Job {job_id} skipped"
        entries.append(make_entry(now, "WARN", "scheduler.Scheduler", message, scheduler_thread))
        return entries

    message = f"Read {records} records from partition {partition} (job={job_id})"
    entries.append(make_entry(now, "INFO", "ingest.Reader", message, thread))

    # 3. The parser checks the records. Sometimes a few are malformed.
    now += random_delay(rng, 5, 40)
    rejected = 0
    level = "INFO"
    if rng.random() < PARSE_REJECT_CHANCE:
        rejected = rng.randint(1, 20)
        level = "WARN"
    good_records = records - rejected
    message = f"Parsed {records} records, {rejected} rejected (job={job_id})"
    entries.append(make_entry(now, level, "ingest.Parser", message, thread))

    # 4. The writer starts saving the good records.
    now += random_delay(rng, 2, 10)
    message = f"Writing batch of {good_records} records (job={job_id})"
    entries.append(make_entry(now, "INFO", "ingest.Writer", message, thread))

    # 5. The storage client uploads the batch (or fails during an incident).
    now += random_delay(rng, 2, 10)
    size_kb = good_records // 2
    upload, upload_ms, upload_failed = upload_entries(rng, now, job_id, size_kb, thread, incident)
    entries.extend(upload)
    now += timedelta(milliseconds=upload_ms)

    # If the upload failed, the writer and the scheduler report it and the job fails.
    if upload_failed:
        message = f"Failed to write batch (job={job_id})"
        entries.append(make_entry(now, "ERROR", "ingest.Writer", message, thread))
        now += random_delay(rng, 2, 10)
        duration_ms = int((now - start).total_seconds() * 1000)
        message = f"Job {job_id} failed after {duration_ms} ms: write error"
        entries.append(make_entry(now, "ERROR", "scheduler.Scheduler", message, scheduler_thread))
        return entries

    # 6. The writer confirms, and the scheduler marks the job as finished.
    now += random_delay(rng, 2, 10)
    message = f"Wrote {good_records} records (job={job_id})"
    entries.append(make_entry(now, "INFO", "ingest.Writer", message, thread))

    now += random_delay(rng, 2, 10)
    duration_ms = int((now - start).total_seconds() * 1000)
    message = f"Job {job_id} finished in {duration_ms} ms"
    entries.append(make_entry(now, "INFO", "scheduler.Scheduler", message, scheduler_thread))
    return entries


# ---------------------------------------------------------------------------
# The main function: many jobs over a period of time
# ---------------------------------------------------------------------------


def generate_pipeline_logs(
    rng: random.Random,
    start: datetime,
    duration_minutes: int,
    jobs_per_second: float,
    incident: Incident | None = None,
) -> list[LogEntry]:
    """Generate pipeline logs for the given time period, sorted by time."""
    end = start + timedelta(minutes=duration_minutes)
    entries: list[LogEntry] = []

    job_id = 1000  # job numbers go up by one
    now = start
    while True:
        # Random gaps between jobs, with the right average.
        now += timedelta(seconds=rng.expovariate(jobs_per_second))
        if now >= end:
            break

        entries.extend(simulate_job(rng, now, job_id, incident))
        job_id += 1

    # Jobs overlap in time, so the lines must be sorted into time order.
    entries.sort(key=lambda entry: entry["timestamp"])
    return entries
