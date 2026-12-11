"""Anomalies: run the detector on a job's saved windows and store what it finds."""

from datetime import timedelta

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from app.anomaly import robust_zscore
from app.anomaly.robust_zscore import DEFAULT_THRESHOLD
from app.db.models.analysis_job import AnalysisJob
from app.db.models.anomaly import Anomaly as AnomalyRow
from app.db.models.metric_window import MetricWindow
from app.features.windows import WindowStats

DETECTOR_NAME = "robust_zscore"

# Starting values for the severity labels. Like the threshold, they are not tuned yet.
HIGH_SCORE = 10.0
MEDIUM_SCORE = 5.0


def severity_of(score: float) -> str:
    """low, medium or high, from how far the value is from normal (the sign is ignored)."""
    size = abs(score)
    if size >= HIGH_SCORE:
        return "high"
    if size >= MEDIUM_SCORE:
        return "medium"
    return "low"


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

    Anomalies saved earlier for this job are replaced.
    """
    windows = read_windows(session, job.id)
    found = robust_zscore.detect_anomalies(windows, threshold)
    seconds = windows[0].window_seconds if windows else 0  # one window size per job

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
