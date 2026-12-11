"""Features: turn the stored log entries of a job's upload into per-service time windows.

This is the database side. The counting itself is done by the pure functions in
app/features/windows.py.
"""

from collections import Counter
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from app.db.models.analysis_job import AnalysisJob
from app.db.models.log_entry import LogEntry
from app.db.models.metric_window import MetricWindow
from app.features.windows import Observation, WindowStats, build_windows

# Rows read from the database at a time, and rows written per insert statement.
READ_CHUNK = 10_000
BATCH_SIZE = 1000

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def read_observations(session: Session, upload_id: int) -> Iterator[Observation]:
    """The entries of an upload, as small Observation records, read in chunks."""
    query = (
        select(LogEntry.timestamp, LogEntry.service, LogEntry.level, LogEntry.trace_id)
        .where(LogEntry.upload_id == upload_id)
        .execution_options(yield_per=READ_CHUNK)  # do not load every row at once
    )
    for timestamp, service, level, trace_id in session.execute(query):
        yield Observation(timestamp, service, level, trace_id)


def window_start_of(moment: datetime, window_seconds: int) -> datetime:
    """The start of the window a moment falls in (windows align to the UTC clock)."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    delta = moment - EPOCH
    whole_seconds = delta.days * 86400 + delta.seconds  # exact integer arithmetic
    return EPOCH + timedelta(seconds=whole_seconds // window_seconds * window_seconds)


def first_seen_counts(
    session: Session, upload_id: int, window_seconds: int
) -> Counter[tuple[str, datetime]]:
    """For each (service, window): how many templates the service wrote there for the first time."""
    query = (
        select(LogEntry.service, LogEntry.template_id, func.min(LogEntry.timestamp))
        .where(LogEntry.upload_id == upload_id, LogEntry.template_id.is_not(None))
        .group_by(LogEntry.service, LogEntry.template_id)
    )
    counts: Counter[tuple[str, datetime]] = Counter()
    for service, _template_id, first_seen in session.execute(query):
        counts[(service, window_start_of(first_seen, window_seconds))] += 1
    return counts


def to_row(job_id: int, stats: WindowStats, new_templates: int = 0) -> dict:
    """The values of one metric_windows row."""
    return {
        "job_id": job_id,
        "service": stats.service,
        "window_start": stats.window_start,
        "window_seconds": stats.window_seconds,
        "entry_count": stats.entry_count,
        "error_count": stats.error_count,
        "warning_count": stats.warning_count,
        "new_template_count": new_templates,
        "features": {"trace_count": stats.trace_count},
    }


def save_windows(session: Session, job: AnalysisJob, window_seconds: int) -> int:
    """Compute the windows of the job's upload and save them. Returns the number of rows.

    Any windows saved earlier for this job are replaced. Raises TooManyWindowsError if the
    result would be too big (nothing is changed in that case).
    """
    # Count first. If this raises, the database has not been touched yet.
    windows = build_windows(read_observations(session, job.upload_id), window_seconds)
    first_seen = first_seen_counts(session, job.upload_id, window_seconds)

    session.execute(delete(MetricWindow).where(MetricWindow.job_id == job.id))
    for start in range(0, len(windows), BATCH_SIZE):
        batch = windows[start : start + BATCH_SIZE]
        rows = [
            to_row(job.id, window, first_seen.get((window.service, window.window_start), 0))
            for window in batch
        ]
        session.execute(insert(MetricWindow), rows)
    session.commit()  # one commit: either every window is saved, or none
    return len(windows)
