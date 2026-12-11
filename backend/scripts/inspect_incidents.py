"""Print what the pipeline found in chosen DEV logs, next to the answer key (read-only).

Run from the backend folder:

    python -m scripts.inspect_incidents "..\\datasets\\generated\\eval_suite" bad_deploy_dev_2

Only dev logs are allowed. The test split is for the final result only.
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


def short(text: str, limit: int = 90) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."


def show_incident(incident: Incident, hypotheses: list[Hypothesis]) -> None:
    print(f"  incident {incident.start_time} -> {incident.end_time}")
    print(f"    severity={getattr(incident, 'severity', None)}  title={incident.title!r}")
    evidence = incident.evidence or {}
    print("    services (earliest trouble first):")
    for item in evidence.get("services", []):
        print(
            f"      {item.get('service')}: anomalies={item.get('anomalies')} "
            f"problem_entries={item.get('problem_entries')} "
            f"first_problem={item.get('first_problem')}"
        )
    print("    attached clusters:")
    for item in evidence.get("clusters", []):
        print(
            f"      size={item.get('size')} in_window={item.get('entries_in_window')} "
            f"share={item.get('share')} text={short(str(item.get('text')))!r}"
        )
    traces = evidence.get("traces") or {}
    print(
        f"    traces: with_problems={traces.get('traces_with_problems')} "
        f"first_service={traces.get('first_service')}"
    )
    print("    hypotheses:")
    for item in hypotheses:
        print(
            f"      #{item.rank} {item.root_cause_service} "
            f"confidence={item.confidence} score={getattr(item, 'score', None)}"
        )


def inspect_one(suite: Path, dataset: dict) -> None:
    labels = json.loads((suite / dataset["labels_file"]).read_text(encoding="utf-8"))
    print(f"\n=== {dataset['name']} ({dataset['scenario']}) ===")
    for key in labels["incidents"]:
        print(
            f"  ANSWER KEY {key['start']} -> {key['end']}  root cause: {key['root_cause_service']}"
        )
    if not labels["incidents"]:
        print("  ANSWER KEY: healthy log, no incident")

    path = suite / dataset["log_file"]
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
            print(f"  job status: {job.status}")
            query = select(Incident).where(Incident.job_id == job.id)
            for incident in session.scalars(query.order_by(Incident.start_time, Incident.id)):
                ranked = select(Hypothesis).where(Hypothesis.incident_id == incident.id)
                hypotheses = list(session.scalars(ranked.order_by(Hypothesis.rank)))
                show_incident(incident, hypotheses)
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Show incidents of chosen dev logs.")
    parser.add_argument("folder", type=Path)
    parser.add_argument("names", nargs="+", help="dataset names, e.g. bad_deploy_dev_2")
    arguments = parser.parse_args()

    manifest = json.loads((arguments.folder / "manifest.json").read_text(encoding="utf-8"))
    by_name = {item["name"]: item for item in manifest["datasets"]}
    for name in arguments.names:
        if name not in by_name:
            parser.error(f"unknown dataset '{name}'")
        if by_name[name]["split"] != "dev":
            parser.error(f"'{name}' is not a dev log. The test split is for the final result only.")
    for name in arguments.names:
        inspect_one(arguments.folder, by_name[name])


if __name__ == "__main__":
    main()
