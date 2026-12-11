"""Anomalies: run the detector on a job's saved windows and store what it finds."""

from datetime import UTC, datetime, timedelta
from typing import Protocol, TypeVar

from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from app.anomaly import robust_zscore
from app.anomaly.robust_zscore import DEFAULT_THRESHOLD
from app.db.models.analysis_job import AnalysisJob
from app.db.models.anomaly import Anomaly as AnomalyRow
from app.db.models.log_entry import LogEntry
from app.db.models.metric_window import MetricWindow
from app.features.windows import WindowStats

DETECTOR_NAME = "robust_zscore"

# Starting values for the severity labels. Like the threshold, they are not tuned yet.
HIGH_SCORE = 10.0
MEDIUM_SCORE = 5.0

# A window that the log covers less than this share of is "partial". A log usually ends in the
# middle of a window, and its few lines look like a collapse of traffic. A partial window can
# only under-count, so a DROP there proves nothing, but a RISE is still real evidence.
# The value is not fitted: the stubs seen so far have coverage near 0, normal windows near 1.
MIN_WINDOW_COVERAGE = 0.5


class HasWindow(Protocol):
    """What the filter needs from an anomaly: where it is and which way it points."""

    window_start: datetime
    score: float  # positive = above normal, negative = below normal


Found = TypeVar("Found", bound=HasWindow)


def severity_of(score: float) -> str:
    """low, medium or high, from how far the value is from normal (the sign is ignored)."""
    size = abs(score)
    if size >= HIGH_SCORE:
        return "high"
    if size >= MEDIUM_SCORE:
        return "medium"
    return "low"


def as_utc(moment: datetime) -> datetime:
    """A moment with a timezone (a value without one is taken as UTC)."""
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment


def window_coverage(
    window_start: datetime, window_seconds: int, first: datetime, last: datetime
) -> float:
    """The share of a window (0 to 1) that lies inside the log's time range."""
    start = as_utc(window_start)
    end = start + timedelta(seconds=window_seconds)
    covered = (min(end, as_utc(last)) - max(start, as_utc(first))).total_seconds()
    return max(covered, 0.0) / window_seconds


def without_unproven_drops(
    found: list[Found],
    window_seconds: int,
    first: datetime,
    last: datetime,
    min_coverage: float = MIN_WINDOW_COVERAGE,
) -> list[Found]:
    """Remove drops in partial windows. Rises, and anything in a well covered window, stay."""
    return [
        anomaly
        for anomaly in found
        if anomaly.score >= 0
        or window_coverage(anomaly.window_start, window_seconds, first, last) >= min_coverage
    ]


def log_time_range(session: Session, upload_id: int) -> tuple[datetime, datetime] | None:
    """The time of the first and the last entry of an upload (None if it has no timestamps)."""
    query = select(func.min(LogEntry.timestamp), func.max(LogEntry.timestamp)).where(
        LogEntry.upload_id == upload_id
    )
    first, last = session.execute(query).one()
    if first is None or last is None:
        return None
    return first, last


def read_windows(session: Session, job_id: int) -> list[WindowStats]:
    """The saved windows of a job, in the form the detector expects."""
    query = select(MetricWindow).where(MetricWindow.job_id == job_id)
    return [
        WindowStats(
            service=row.service,
            window_start=row.window_start,
            window_seconds=row.window_seconds,
            entry_count=row.entry_count,
            error_count=row.error_count,
            warning_count=row.warning_count,
            trace_count=(row.features or {}).get("trace_count", 0),
        )
        for row in session.scalars(query)
    ]


def save_anomalies(session: Session, job: AnalysisJob, threshold: float = DEFAULT_THRESHOLD) -> int:
    """Detect anomalies in the job's windows and save them. Returns how many were found.

    Drops in windows that the log covers only in small part (usually the last one) are left out.
    Anomalies saved earlier for this job are replaced.
    """
    windows = read_windows(session, job.id)
    seconds = windows[0].window_seconds if windows else 0  # one window size per job
    found = robust_zscore.detect_anomalies(windows, threshold)
    time_range = log_time_range(session, job.upload_id)
    if time_range is not None:
        found = without_unproven_drops(found, seconds, *time_range)

    session.execute(delete(AnomalyRow).where(AnomalyRow.job_id == job.id))
    if found:
        rows = [
            {
                "job_id": job.id,
                "service": anomaly.service,
                "metric": anomaly.metric,
                "window_start": anomaly.window_start,
                "window_end": anomaly.window_start + timedelta(seconds=seconds),
                "observed_value": float(anomaly.value),
                "baseline_value": anomaly.baseline,
                "score": abs(anomaly.score),  # the table says "higher = more unusual"
                "detector": DETECTOR_NAME,
                "severity": severity_of(anomaly.score),
            }
            for anomaly in found
        ]
        session.execute(insert(AnomalyRow), rows)
    session.commit()
    return len(found)
