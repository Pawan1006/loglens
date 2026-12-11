"""Dev tool: run the anomaly detector on each sample log and list what it finds.

Run from the backend folder:
    python -m scripts.anomaly_report "..\\datasets\\samples"

It uses a throwaway in-memory database, so nothing in your real data folder changes.
"""

import argparse
import hashlib
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.anomaly.robust_zscore import DEFAULT_THRESHOLD
from app.db import models  # noqa: F401  (importing registers every table)
from app.db.base import Base
from app.db.models.anomaly import Anomaly
from app.db.models.upload import Upload
from app.services.anomalies import save_anomalies
from app.services.features import save_windows
from app.services.ingest import ingest_upload
from app.services.jobs import create_job

SAMPLE_SUFFIXES = {".jsonl", ".log"}
DEFAULT_INCIDENT_START = "2026-03-01T10:05:00Z"
DEFAULT_INCIDENT_END = "2026-03-01T10:07:00Z"
MAX_LINES = 40  # lines printed per file


def parse_time(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


def analyse(
    path: Path, window_seconds: int, threshold: float, start: datetime, end: datetime
) -> None:
    engine = create_engine("sqlite://")  # in memory, thrown away at the end
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        upload = Upload(
            filename=path.name,
            stored_path=path.name,
            size_bytes=path.stat().st_size,
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        session.add(upload)
        session.commit()

        ingest_upload(session, upload.id, path)
        job = create_job(session, upload.id, {"window_seconds": window_seconds})
        save_windows(session, job, window_seconds)
        count = save_anomalies(session, job, threshold)
        query = select(Anomaly).where(Anomaly.job_id == job.id)
        rows = list(session.scalars(query.order_by(Anomaly.window_start, Anomaly.service)))

    inside = [row for row in rows if start <= row.window_start < end]
    print(f"\n=== {path.name} ===")
    print(
        f"anomalies: {count} (inside the incident window: {len(inside)}, outside: {count - len(inside)})"
    )
    print(
        f"{'window':<9}{'service':<22}{'metric':<15}{'value':>8}{'typical':>9}{'score':>8}  severity"
    )
    for row in rows[:MAX_LINES]:
        marker = "  <- incident" if start <= row.window_start < end else ""
        print(
            f"{row.window_start:%H:%M:%S} {row.service:<22}{row.metric:<15}"
            f"{row.observed_value:>8.1f}{row.baseline_value:>9.1f}{row.score:>8.1f}  "
            f"{row.severity}{marker}"
        )
    if count > MAX_LINES:
        print(f"... and {count - MAX_LINES} more")


def main() -> None:
    parser = argparse.ArgumentParser(description="Show anomalies found in sample logs.")
    parser.add_argument("folder", type=Path, help="folder with sample log files")
    parser.add_argument("--window-seconds", type=int, default=60)
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    parser.add_argument("--incident-start", default=DEFAULT_INCIDENT_START)
    parser.add_argument("--incident-end", default=DEFAULT_INCIDENT_END)
    arguments = parser.parse_args()

    start = parse_time(arguments.incident_start)
    end = parse_time(arguments.incident_end)
    files = sorted(p for p in arguments.folder.iterdir() if p.suffix in SAMPLE_SUFFIXES)
    print(
        f"threshold {arguments.threshold}, incident window {start:%H:%M:%S} to {end:%H:%M:%S} UTC"
    )
    for path in files:
        analyse(path, arguments.window_seconds, arguments.threshold, start, end)


if __name__ == "__main__":
    main()
