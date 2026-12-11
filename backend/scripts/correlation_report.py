"""Dev tool: run the whole pipeline on each sample log and show the incidents it finds.

Run from the backend folder:
    python -m scripts.correlation_report "..\\datasets\\samples"

Everything happens in a temporary folder, so nothing in your real data folder changes.
"""

import argparse
import hashlib
import json
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.db import models  # noqa: F401  (importing registers every table)
from app.db.base import Base
from app.db.models.anomaly import Anomaly
from app.db.models.incident import Incident
from app.db.models.upload import Upload
from app.db.session import create_session_factory
from app.services import jobs, worker

SAMPLE_SUFFIXES = {".jsonl", ".log"}
MAX_CLUSTERS_SHOWN = 8
MAX_HOPS_SHOWN = 5


def read_key(path: Path) -> dict | None:
    """The answer key of the first incident, or None for a healthy log."""
    labels = json.loads(path.with_suffix(".labels.json").read_text(encoding="utf-8"))
    return labels["incidents"][0] if labels["incidents"] else None


def parse(text: str) -> datetime:
    return datetime.fromisoformat(text)


def hms(text: str | None) -> str:
    """The time of day of an ISO text, or dashes."""
    return text[11:19] if text else "--:--:--"


def show_incident(number: int, incident: Incident, key: dict | None) -> None:
    services = incident.affected_services or []
    print(f"incident {number}: {incident.title}")
    print(
        f"  severity {incident.severity}, "
        f"{incident.start_time:%H:%M:%S}-{incident.end_time:%H:%M:%S}, services: {services}"
    )
    if key:
        root = key["root_cause_service"]
        where = (
            f"position {services.index(root) + 1} of {len(services)}"
            if root in services
            else "NOT in the incident"
        )
        print(f"  answer key: root cause service '{root}': {where}")
        missing = [name for name in key["affected_services"] if name not in services]
        extra = [name for name in services if name not in key["affected_services"]]
        print(
            f"  key services missing from the incident: {missing or 'none'}; extra: {extra or 'none'}"
        )
        overlaps = incident.start_time < parse(key["end"]) and incident.end_time > parse(
            key["start"]
        )
        print(f"  overlaps the key window {hms(key['start'])}-{hms(key['end'])}: {overlaps}")

    evidence = incident.evidence
    print("  services, earliest trouble first (first anomaly, first problem entry):")
    for row in evidence["services"]:
        print(
            f"    {row['service']:<16} {hms(row['first_anomaly'])}  {hms(row['first_problem'])}"
            f"  anomalies={row['anomalies']} problem_entries={row['problem_entries']}"
        )

    clusters = evidence["clusters"]
    print(f"  clusters attached: {len(clusters)}")
    for cluster in clusters[:MAX_CLUSTERS_SHOWN]:
        print(
            f"    #{cluster['cluster_id']} share={cluster['share']} "
            f"in_window={cluster['entries_in_window']}/{cluster['size']} "
            f"first={hms(cluster['first_seen'])}  {cluster['text']}"
        )
        names = ", ".join(f"{item['service']}({item['entries']})" for item in cluster["services"])
        print(f"        services: {names}")
    if key:
        pattern = key["root_cause_pattern"]
        attached = any(pattern in cluster["text"] for cluster in clusters)
        print(f"  root cause pattern '{pattern}' cluster attached: {attached}")

    traces = evidence["traces"]
    print(
        f"  traces with problems: {traces['traces_with_problems']}, "
        f"across services: {traces['traces_across_services']}, truncated: {traces['truncated']}"
    )
    first = ", ".join(f"{item['service']}={item['traces']}" for item in traces["first_service"])
    print(f"    first failing service per trace: {first or 'none'}")
    for hop in traces["hops"][:MAX_HOPS_SHOWN]:
        print(f"    {hop['from']} -> {hop['to']}: {hop['traces']} traces")


def report(path: Path) -> None:
    print(f"\n=== {path.name} ===")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        data_dir = Path(folder)
        (data_dir / "uploads").mkdir()
        shutil.copy(path, data_dir / "uploads" / path.name)
        engine = create_engine(f"sqlite:///{(data_dir / 'report.db').as_posix()}")
        Base.metadata.create_all(engine)
        with Session(engine) as session:
            upload = Upload(
                filename=path.name,
                stored_path=f"uploads/{path.name}",
                size_bytes=path.stat().st_size,
                sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            )
            session.add(upload)
            session.commit()
            job = jobs.create_job(session, upload.id)

            worker.process_next_job(create_session_factory(engine), data_dir)

            session.refresh(job)
            print(f"job status: {job.status}")
            if job.status == "completed":
                anomaly_count = session.scalar(select(func.count()).select_from(Anomaly))
                found = list(session.scalars(select(Incident).order_by(Incident.start_time)))
                print(f"anomalies: {anomaly_count}, incidents: {len(found)}")
                key = read_key(path)
                for number, incident in enumerate(found, start=1):
                    show_incident(number, incident, key)
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Show the incidents found in sample logs.")
    parser.add_argument("folder", type=Path, help="folder with sample log files")
    arguments = parser.parse_args()

    for path in sorted(p for p in arguments.folder.iterdir() if p.suffix in SAMPLE_SUFFIXES):
        report(path)


if __name__ == "__main__":
    main()
