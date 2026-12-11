"""Dev tool: run the whole pipeline on each sample log and show the ranked hypotheses.

Run from the backend folder:
    python -m scripts.ranking_report "..\\datasets\\samples"

Everything happens in a temporary folder, so nothing in your real data folder changes.
"""

import argparse
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db import models  # noqa: F401  (importing registers every table)
from app.db.base import Base
from app.db.models.hypothesis import Hypothesis
from app.db.models.incident import Incident
from app.db.models.upload import Upload
from app.db.session import create_session_factory
from app.services import jobs, worker

SAMPLE_SUFFIXES = {".jsonl", ".log"}


def read_key(path: Path) -> dict | None:
    """The answer key of the first incident, or None for a healthy log."""
    labels = json.loads(path.with_suffix(".labels.json").read_text(encoding="utf-8"))
    return labels["incidents"][0] if labels["incidents"] else None


def show_incident(session: Session, number: int, incident: Incident, key: dict | None) -> None:
    query = select(Hypothesis).where(Hypothesis.incident_id == incident.id)
    hypotheses = list(session.scalars(query.order_by(Hypothesis.rank)))
    print(f"incident {number}: {incident.title}")
    if key:
        root = key["root_cause_service"]
        ranks = [h.rank for h in hypotheses if h.root_cause_service == root]
        where = f"ranked #{ranks[0]} of {len(hypotheses)}" if ranks else "NOT in the ranking"
        print(f"  answer key root cause service '{root}': {where}")
    for hypothesis in hypotheses:
        print(
            f"  #{hypothesis.rank} {hypothesis.root_cause_service:<20} "
            f"score={hypothesis.score:.3f} confidence={hypothesis.confidence}"
        )
        for signal in hypothesis.evidence:
            print(
                f"        {signal['signal']:<17} value={signal['value']:.2f} "
                f"weight={signal['weight']:.2f}  {signal['detail']}"
            )
    if hypotheses:
        print(f"  description of #1: {hypotheses[0].description}")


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
                found = list(session.scalars(select(Incident).order_by(Incident.start_time)))
                print(f"incidents: {len(found)}")
                key = read_key(path)
                for number, incident in enumerate(found, start=1):
                    show_incident(session, number, incident, key)
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Show ranked hypotheses of sample logs.")
    parser.add_argument("folder", type=Path, help="folder with sample log files")
    arguments = parser.parse_args()

    for path in sorted(p for p in arguments.folder.iterdir() if p.suffix in SAMPLE_SUFFIXES):
        report(path)


if __name__ == "__main__":
    main()
