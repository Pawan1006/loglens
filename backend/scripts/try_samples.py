"""Run the real LLM on incidents that the real pipeline found in DEV logs (nothing is stored).

Run from the backend folder, with Ollama running and the model pulled:

    python -m scripts.try_samples "..\\datasets\\generated\\eval_suite"
    python -m scripts.try_samples "..\\datasets\\generated\\eval_suite" bad_deploy_dev_2
    python -m scripts.try_samples "..\\datasets\\generated\\eval_suite" --no-llm

With no names it takes the first dev log of each scenario that has an incident (at most 4).
Only dev logs are allowed. The test split is for the final result only.
"""

import argparse
import hashlib
import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db import models  # noqa: F401  (importing registers every table)
from app.db.base import Base
from app.db.models.hypothesis import Hypothesis
from app.db.models.incident import Incident
from app.db.models.upload import Upload
from app.db.session import create_session_factory
from app.explain.adapter import hypotheses_input, incident_input
from app.explain.generate import explain_incident, statements_for
from app.explain.ollama_client import OllamaClient
from app.services import jobs, worker
from scripts.try_llm import ShowingClient


def run_pipeline(path: Path) -> list[tuple[dict[str, Any], list[dict[str, Any]]]]:
    """Run the whole pipeline on one log. Returns (incident, hypotheses) as plain dicts."""
    found = []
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
                rows = list(session.scalars(ranked.order_by(Hypothesis.rank)))
                found.append((incident_input(incident), hypotheses_input(rows)))
        engine.dispose()
    return found


def choose(folder: Path, manifest: dict[str, Any], names: list[str]) -> list[dict[str, Any]]:
    """The datasets to run: the named ones, or the first dev log with an incident per scenario."""
    if names:
        by_name = {item["name"]: item for item in manifest["datasets"]}
        for name in names:
            if name not in by_name:
                raise SystemExit(f"unknown dataset '{name}'")
            if by_name[name]["split"] != "dev":
                raise SystemExit(f"'{name}' is not a dev log. The test split is for the end.")
        return [by_name[name] for name in names]
    chosen: dict[str, dict[str, Any]] = {}
    for item in manifest["datasets"]:
        if item["split"] != "dev" or item["scenario"] in chosen:
            continue
        labels = json.loads((folder / item["labels_file"]).read_text(encoding="utf-8"))
        if labels["incidents"]:
            chosen[item["scenario"]] = item
    return list(chosen.values())[:4]


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the LLM on real dev incidents.")
    parser.add_argument("folder", type=Path)
    parser.add_argument("names", nargs="*", help="dataset names, e.g. bad_deploy_dev_2")
    parser.add_argument("--no-llm", action="store_true", help="rule-based explanation only")
    arguments = parser.parse_args()

    manifest = json.loads((arguments.folder / "manifest.json").read_text(encoding="utf-8"))
    settings = get_settings()
    client = None
    if not arguments.no_llm:
        inner = OllamaClient(
            base_url=settings.ollama_url,
            model=settings.ollama_model,
            timeout=settings.ollama_timeout_seconds,
        )
        client = ShowingClient(inner)

    for dataset in choose(arguments.folder, manifest, arguments.names):
        labels = json.loads((arguments.folder / dataset["labels_file"]).read_text(encoding="utf-8"))
        print(f"\n######## {dataset['name']} ({dataset['scenario']}) ########")
        for key in labels["incidents"]:
            print(
                f"ANSWER KEY {key['start']} -> {key['end']}  root cause: {key['root_cause_service']}"
            )
        for incident, hypotheses in run_pipeline(arguments.folder / dataset["log_file"]):
            result = explain_incident(incident, hypotheses, client)
            print(f"\n--- incident {incident['start']} -> {incident['end']} ---")
            print("VERIFIED STATEMENTS:")
            for number, text in enumerate(statements_for(result.explanation), start=1):
                print(f"  S{number}: {text}")
            print(f"source={result.source} attempts={result.attempts} seconds={result.seconds:.1f}")
            print(f"problem:   {result.problem}")
            print(f"narrative: {result.narrative}")


if __name__ == "__main__":
    main()
