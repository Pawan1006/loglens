"""Features: turn the stored log entries of a job's upload into per-service time windows.

This is the database side. The counting itself is done by the pure functions in
app/features/windows.py.
"""

from collections.abc import Iterator

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from app.db.models.analysis_job import AnalysisJob
from app.db.models.log_entry import LogEntry
from app.db.models.metric_window import MetricWindow
from app.features.windows import Observation, WindowStats, build_windows

# Rows read from the database at a time, and rows written per insert statement.
READ_CHUNK = 10_000
BATCH_SIZE = 1000


def read_observations(session: Session, upload_id: int) -> Iterator[Observation]:
    """The entries of an upload, as small Observation records, read in chunks."""
    query = (
        select(LogEntry.timestamp, LogEntry.service, LogEntry.level, LogEntry.trace_id)
        .where(LogEntry.upload_id == upload_id)
        .execution_options(yield_per=READ_CHUNK)  # do not load every row at once
    )
    for timestamp, service, level, trace_id in session.execute(query):
        yield Observation(timestamp, service, level, trace_id)


def to_row(job_id: int, stats: WindowStats) -> dict:
    """The values of one metric_windows row."""
    return {
        "job_id": job_id,
        "service": stats.service,
        "window_start": stats.window_start,
        "window_seconds": stats.window_seconds,
        "entry_count": stats.entry_count,
        "error_count": stats.error_count,
        "warning_count": stats.warning_count,
        "new_template_count": 0,  # filled in later, when message templates exist (M8)
        "features": {"trace_count": stats.trace_count},
    }


def save_windows(session: Session, job: AnalysisJob, window_seconds: int) -> int:
    """Compute the windows of the job's upload and save them. Returns the number of rows.

    Any windows saved earlier for this job are replaced. Raises TooManyWindowsError if the
    result would be too big (nothing is changed in that case).
    """
    # Count first. If this raises, the database has not been touched yet.
    windows = build_windows(read_observations(session, job.upload_id), window_seconds)

    session.execute(delete(MetricWindow).where(MetricWindow.job_id == job.id))
    for start in range(0, len(windows), BATCH_SIZE):
        batch = windows[start : start + BATCH_SIZE]
        session.execute(insert(MetricWindow), [to_row(job.id, window) for window in batch])
    session.commit()  # one commit: either every window is saved, or none
    return len(windows)
