"""Dev tool: compute the time windows of each sample log and show how the incident stands out.

Run from the backend folder:
    python -m scripts.window_report "..\\datasets\\samples"

It uses a throwaway in-memory database, so nothing in your real data folder changes.
"""

import argparse
import hashlib
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db import models  # noqa: F401  (importing registers every table)
from app.db.base import Base
from app.db.models.metric_window import MetricWindow
from app.db.models.upload import Upload
from app.services.features import save_windows
from app.services.ingest import ingest_upload
from app.services.jobs import create_job

SAMPLE_SUFFIXES = {".jsonl", ".log"}
DEFAULT_INCIDENT_START = "2026-03-01T10:05:00Z"
DEFAULT_INCIDENT_END = "2026-03-01T10:07:00Z"


def parse_time(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


def average(values: list[int]) -> float:
    return sum(values) / len(values) if values else 0.0


def analyse(path: Path, window_seconds: int, start: datetime, end: datetime) -> None:
    """Ingest one file, build its windows, and print before/during/after per service."""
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

        result = ingest_upload(session, upload.id, path)
        job = create_job(session, upload.id, {"window_seconds": window_seconds})
        count = save_windows(session, job, window_seconds)
        rows = list(session.scalars(select(MetricWindow).where(MetricWindow.job_id == job.id)))

    total = sum(row.entry_count for row in rows)
    print(f"\n=== {path.name}  ({result.format}) ===")
    print(f"entries ingested: {result.entries}, entries in windows: {total}, windows: {count}")
    first = min(row.window_start for row in rows)
    last = max(row.window_start for row in rows)
    print(f"windows run from {first:%H:%M:%S} to {last:%H:%M:%S} UTC ({window_seconds} s each)")

    print(
        f"{'service':<22}{'entries/window':>26}{'errors':>16}{'warnings':>16}   peak error window"
    )
    print(f"{'':<22}{'before  during  after':>26}{'b   d   a':>16}{'b   d   a':>16}")
    for service in sorted({row.service for row in rows}):
        mine = [row for row in rows if row.service == service]
        parts = {
            "before": [r for r in mine if r.window_start < start],
            "during": [r for r in mine if start <= r.window_start < end],
            "after": [r for r in mine if r.window_start >= end],
        }
        per_window = "  ".join(
            f"{average([r.entry_count for r in parts[name]]):>6.1f}" for name in parts
        )
        errors = " ".join(f"{sum(r.error_count for r in parts[name]):>3}" for name in parts)
        warnings = " ".join(f"{sum(r.warning_count for r in parts[name]):>3}" for name in parts)
        peak = max(mine, key=lambda r: (r.error_count, -r.window_start.timestamp()))
        peak_text = (
            f"{peak.window_start:%H:%M:%S} ({peak.error_count})" if peak.error_count else "-"
        )
        print(f"{service:<22}{per_window:>26}{errors:>16}{warnings:>16}   {peak_text}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Show time windows of sample logs.")
    parser.add_argument("folder", type=Path, help="folder with sample log files")
    parser.add_argument("--window-seconds", type=int, default=60)
    parser.add_argument("--incident-start", default=DEFAULT_INCIDENT_START)
    parser.add_argument("--incident-end", default=DEFAULT_INCIDENT_END)
    arguments = parser.parse_args()

    start = parse_time(arguments.incident_start)
    end = parse_time(arguments.incident_end)
    files = sorted(p for p in arguments.folder.iterdir() if p.suffix in SAMPLE_SUFFIXES)
    print(f"incident window: {start:%H:%M:%S} to {end:%H:%M:%S} UTC")
    print("'before' = windows starting before the incident, 'after' = from its end onward")
    for path in files:
        analyse(path, arguments.window_seconds, start, end)


if __name__ == "__main__":
    main()
