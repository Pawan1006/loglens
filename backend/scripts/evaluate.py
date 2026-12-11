"""Evaluate the whole pipeline on the generated suite, against the answer keys.

Run from the backend folder (it takes a few minutes):

    python -m scripts.evaluate "..\\datasets\\generated\\eval_suite"
    python -m scripts.evaluate "..\\datasets\\generated\\eval_suite" --output "..\\datasets\\generated\\dev_before.json"

The dev split is for looking at results and adjusting. The test split is for the final result
only: it needs --confirm-final and it can be run once (a record file is written after it).
"""

import argparse
import hashlib
import json
import shutil
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db import models  # noqa: F401  (importing registers every table)
from app.db.base import Base
from app.db.models.hypothesis import Hypothesis
from app.db.models.incident import Incident
from app.db.models.upload import Upload
from app.db.session import create_session_factory
from app.evaluation.metrics import (
    FoundIncident,
    Outcome,
    ensure_split_allowed,
    format_report,
    judge,
)
from app.services import jobs, worker

LOCK_NAME = "test_split_used.json"


def run_pipeline(path: Path) -> tuple[str, dict[str, Any], list[FoundIncident]]:
    """Run every worker stage on one log in a temporary folder. Nothing real is changed."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        data_dir = Path(folder)
        (data_dir / "uploads").mkdir()
        shutil.copy(path, data_dir / "uploads" / path.name)
        engine = create_engine(f"sqlite:///{(data_dir / 'run.db').as_posix()}")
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
            found = []
            if job.status == "completed":
                query = select(Incident).where(Incident.job_id == job.id)
                for incident in session.scalars(query.order_by(Incident.start_time, Incident.id)):
                    hypotheses = list(
                        session.scalars(
                            select(Hypothesis)
                            .where(Hypothesis.incident_id == incident.id)
                            .order_by(Hypothesis.rank)
                        )
                    )
                    found.append(
                        FoundIncident(
                            incident.start_time,
                            incident.end_time,
                            [item.root_cause_service for item in hypotheses],
                            hypotheses[0].confidence if hypotheses else None,
                        )
                    )
            result = (job.status, dict(job.parameters or {}), found)
        engine.dispose()
    return result


def evaluate_dataset(suite: Path, dataset: dict[str, Any]) -> tuple[Outcome, dict[str, Any]]:
    labels = json.loads((suite / dataset["labels_file"]).read_text(encoding="utf-8"))
    key = labels["incidents"][0] if labels["incidents"] else None
    status, parameters, found = run_pipeline(suite / dataset["log_file"])
    return judge(dataset["name"], dataset["scenario"], key, status, found), parameters


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate the pipeline on the generated suite.")
    parser.add_argument("folder", type=Path, help="the suite folder (it has a manifest.json)")
    parser.add_argument("--split", choices=["dev", "test"], default="dev")
    parser.add_argument("--confirm-final", action="store_true", help="needed for the test split")
    parser.add_argument("--output", type=Path, help="also save the full results as JSON")
    arguments = parser.parse_args()

    lock = arguments.folder / LOCK_NAME
    try:
        ensure_split_allowed(arguments.split, arguments.confirm_final, lock.exists())
    except ValueError as error:
        parser.error(str(error))

    manifest = json.loads((arguments.folder / "manifest.json").read_text(encoding="utf-8"))
    datasets = sorted(
        (item for item in manifest["datasets"] if item["split"] == arguments.split),
        key=lambda item: (item["scenario"], item["seed"]),
    )

    outcomes = []
    settings: dict[str, Any] = {}
    for dataset in datasets:
        print(f"running {dataset['name']} ...", flush=True)
        outcome, parameters = evaluate_dataset(arguments.folder, dataset)
        settings = settings or parameters
        outcomes.append(outcome)
        print(
            f"  incidents={outcome.incidents} detected={outcome.detected} "
            f"rank={outcome.rank} confidence={outcome.confidence}",
            flush=True,
        )

    print()
    print(format_report(outcomes, arguments.split))

    record = {
        "split": arguments.split,
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "settings": settings,  # what the pipeline recorded, so the run can be reproduced
        "outcomes": [outcome._asdict() for outcome in outcomes],
    }
    if arguments.output:
        arguments.output.write_text(json.dumps(record, indent=2), encoding="utf-8")
    if arguments.split == "test":
        lock.write_text(json.dumps(record, indent=2), encoding="utf-8")
        print(f"\nThe test split is now used. The record is in {lock}.")


if __name__ == "__main__":
    main()
