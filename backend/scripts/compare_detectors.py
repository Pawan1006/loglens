"""Dev tool: compare the baseline detector with the Isolation Forest on the sample logs.

Run from the backend folder:
    python -m scripts.compare_detectors "..\\datasets\\samples"

The incident of each sample is read from its answer key (<name>.labels.json).
It uses a throwaway in-memory database, so nothing in your real data folder changes.
"""

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.anomaly.isolation_forest import detect_window_anomalies
from app.anomaly.robust_zscore import detect_anomalies
from app.db import models  # noqa: F401  (importing registers every table)
from app.db.base import Base
from app.db.models.upload import Upload
from app.features.windows import WindowStats
from app.services.anomalies import read_windows
from app.services.features import save_windows
from app.services.ingest import ingest_upload
from app.services.jobs import create_job

SAMPLE_SUFFIXES = {".jsonl", ".log"}
MAX_LISTED = 12  # windows listed per group

Key = tuple[str, datetime]  # (service, window start)


def windows_of(path: Path, window_seconds: int) -> list[WindowStats]:
    """Ingest a file into a throwaway database and return its windows."""
    engine = create_engine("sqlite://")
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
        return read_windows(session, job.id)


def load_incident(path: Path) -> dict | None:
    """The incident from the answer key next to the log file, or None for a normal log."""
    labels = json.loads(path.with_suffix(".labels.json").read_text(encoding="utf-8"))
    if not labels["incidents"]:
        return None
    incident = labels["incidents"][0]
    return {
        "start": datetime.fromisoformat(incident["start"]).astimezone(UTC),
        "end": datetime.fromisoformat(incident["end"]).astimezone(UTC),
        "root": incident["root_cause_service"],
        "affected": set(incident["affected_services"]),
    }


def inside(moment: datetime, incident: dict | None) -> bool:
    return incident is not None and incident["start"] <= moment < incident["end"]


def stats(flagged: set[Key], incident: dict | None) -> dict[str, object]:
    """Numbers that describe how well one detector did on one file."""
    hits = {key for key in flagged if inside(key[1], incident)}
    services = {service for service, _ in hits}
    result: dict[str, object] = {
        "windows flagged": len(flagged),
        "inside the incident": len(hits),
        "outside (false alarms)": len(flagged) - len(hits),
    }
    if incident is None:
        result["root cause flagged"] = "-"
        result["affected services flagged"] = "-"
        result["unaffected services flagged"] = "-"
    else:
        result["root cause flagged"] = "yes" if incident["root"] in services else "no"
        result["affected services flagged"] = (
            f"{len(services & incident['affected'])}/{len(incident['affected'])}"
        )
        result["unaffected services flagged"] = len(services - incident["affected"])
    return result


def list_windows(title: str, keys: list[Key], scores: dict[Key, float] | None = None) -> None:
    print(f"  {title}: {len(keys)}")
    for key in keys[:MAX_LISTED]:
        service, start = key
        extra = f"  score {scores[key]:.2f}" if scores and key in scores else ""
        print(f"    {start:%H:%M:%S}  {service}{extra}")
    if len(keys) > MAX_LISTED:
        print(f"    ... and {len(keys) - MAX_LISTED} more")


def compare(path: Path, window_seconds: int) -> None:
    windows = windows_of(path, window_seconds)
    incident = load_incident(path)

    baseline = {(a.service, a.window_start) for a in detect_anomalies(windows)}
    forest_scores = {(a.service, a.window_start): a.score for a in detect_window_anomalies(windows)}
    forest = set(forest_scores)

    print(f"\n=== {path.name} ===")
    if incident:
        print(
            f"incident {incident['start']:%H:%M:%S}-{incident['end']:%H:%M:%S}, "
            f"root cause: {incident['root']}"
        )
    else:
        print("no incident (a normal log: every flagged window is a false alarm)")

    left, right = stats(baseline, incident), stats(forest, incident)
    print(f"  {'':<30}{'baseline':>10}{'forest':>10}")
    for label in left:
        print(f"  {label:<30}{left[label]!s:>10}{right[label]!s:>10}")

    print(f"  both flag {len(baseline & forest)} windows")
    list_windows("only the forest", sorted(forest - baseline, key=lambda k: k[1]), forest_scores)
    list_windows("only the baseline", sorted(baseline - forest, key=lambda k: k[1]))


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare the two anomaly detectors.")
    parser.add_argument("folder", type=Path, help="folder with sample log files")
    parser.add_argument("--window-seconds", type=int, default=60)
    arguments = parser.parse_args()

    files = sorted(p for p in arguments.folder.iterdir() if p.suffix in SAMPLE_SUFFIXES)
    for path in files:
        compare(path, arguments.window_seconds)


if __name__ == "__main__":
    main()
