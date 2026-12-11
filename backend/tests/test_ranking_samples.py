"""Tests that run the whole pipeline on the five sample logs and check the ranking.

Every fact here was read from a real ranking_report run, not guessed.

IMPORTANT: the ranking was designed after looking at these five logs. These tests protect
that behaviour (they catch accidental changes). They do not prove that the method works on
other logs: that is for the held-out suite in the evaluation milestone.
"""

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.db import models  # noqa: F401  (importing registers every table)
from app.db.base import Base
from app.db.models.hypothesis import Hypothesis
from app.db.models.incident import Incident
from app.db.models.upload import Upload
from app.db.session import create_session_factory
from app.ranking.scoring import ONSET_SCALE_SECONDS, SIGNAL_WEIGHTS
from app.services import jobs, worker

SAMPLES = Path(__file__).resolve().parents[2] / "datasets" / "samples"

ALL_SAMPLES = [
    "bad_deploy.jsonl",
    "db_timeout.jsonl",
    "memory_leak.jsonl",
    "normal_baseline.jsonl",
    "storage_outage.log",
]
INCIDENT_SAMPLES = [
    "bad_deploy.jsonl",
    "db_timeout.jsonl",
    "memory_leak.jsonl",
    "storage_outage.log",
]

# Confidence of the first hypothesis. The plain-text log has no trace ids, so it stays "medium".
CONFIDENCE = {
    "bad_deploy.jsonl": "high",
    "db_timeout.jsonl": "high",
    "memory_leak.jsonl": "high",
    "storage_outage.log": "medium",
}

# The signals of the first hypothesis: all three with trace ids, two without.
THREE = ["trace_first", "earliest_onset", "detector_flagged"]
TWO = ["earliest_onset", "detector_flagged"]
SIGNALS = {
    "bad_deploy.jsonl": THREE,
    "db_timeout.jsonl": THREE,
    "memory_leak.jsonl": THREE,
    "storage_outage.log": TWO,
}


class Run(NamedTuple):
    parameters: dict[str, Any]  # the settings the job recorded
    hypotheses: list[list[dict[str, Any]]]  # for each incident, its hypotheses by rank


def key_of(name: str) -> dict[str, Any]:
    """The answer key of the sample's incident."""
    labels = json.loads((SAMPLES / name).with_suffix(".labels.json").read_text(encoding="utf-8"))
    return labels["incidents"][0]


def run_sample(engine: Engine, factory: sessionmaker, data_dir: Path, name: str) -> Run:
    """Run the real pipeline (every worker stage) on one sample and read the hypotheses back."""
    path = SAMPLES / name
    shutil.copy(path, data_dir / "uploads" / name)
    with Session(engine) as session:
        upload = Upload(
            filename=name,
            stored_path=f"uploads/{name}",
            size_bytes=path.stat().st_size,
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        session.add(upload)
        session.commit()
        job = jobs.create_job(session, upload.id)

        worker.process_next_job(factory, data_dir)

        session.refresh(job)
        assert job.status == "completed"
        query = select(Incident).where(Incident.job_id == job.id)
        ranked = []
        for incident in session.scalars(query.order_by(Incident.start_time, Incident.id)).all():
            rows = session.scalars(
                select(Hypothesis)
                .where(Hypothesis.incident_id == incident.id)
                .order_by(Hypothesis.rank)
            )
            ranked.append(
                [
                    {
                        "rank": row.rank,
                        "service": row.root_cause_service,
                        "score": row.score,
                        "confidence": row.confidence,
                        "evidence": row.evidence,
                    }
                    for row in rows
                ]
            )
        return Run(dict(job.parameters or {}), ranked)


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Run]:
    """The hypotheses of each sample, from one pipeline run per sample."""
    data_dir = tmp_path_factory.mktemp("samples")
    (data_dir / "uploads").mkdir()
    engine = create_engine(f"sqlite:///{(data_dir / 'samples.db').as_posix()}")
    Base.metadata.create_all(engine)
    factory = create_session_factory(engine)
    results = {name: run_sample(engine, factory, data_dir, name) for name in ALL_SAMPLES}
    engine.dispose()
    return results


def test_a_healthy_log_has_no_hypotheses(runs: dict[str, Run]) -> None:
    assert runs["normal_baseline.jsonl"].hypotheses == []


@pytest.mark.parametrize("name", INCIDENT_SAMPLES)
def test_the_root_cause_service_is_ranked_first(runs: dict[str, Run], name: str) -> None:
    (ranked,) = runs[name].hypotheses

    assert ranked[0]["rank"] == 1
    assert ranked[0]["service"] == key_of(name)["root_cause_service"]


@pytest.mark.parametrize("name", INCIDENT_SAMPLES)
def test_the_root_cause_is_strictly_ahead_of_the_second(runs: dict[str, Run], name: str) -> None:
    (ranked,) = runs[name].hypotheses

    assert ranked[0]["score"] > ranked[1]["score"]  # not a tie settled by alphabetical order


@pytest.mark.parametrize("name", INCIDENT_SAMPLES)
def test_the_confidence_of_the_first_hypothesis(runs: dict[str, Run], name: str) -> None:
    (ranked,) = runs[name].hypotheses

    assert ranked[0]["confidence"] == CONFIDENCE[name]
    assert {item["confidence"] for item in ranked[1:]} == {"low"}


@pytest.mark.parametrize("name", INCIDENT_SAMPLES)
def test_the_signals_used_depend_on_the_trace_ids(runs: dict[str, Run], name: str) -> None:
    (ranked,) = runs[name].hypotheses

    assert [signal["signal"] for signal in ranked[0]["evidence"]] == SIGNALS[name]


@pytest.mark.parametrize("name", INCIDENT_SAMPLES)
def test_the_weights_of_a_hypothesis_add_up_to_one(runs: dict[str, Run], name: str) -> None:
    (ranked,) = runs[name].hypotheses

    for item in ranked:
        total = sum(signal["weight"] for signal in item["evidence"])
        assert total == pytest.approx(1.0, abs=0.01)


@pytest.mark.parametrize("name", ALL_SAMPLES)
def test_the_ranking_settings_are_recorded(runs: dict[str, Run], name: str) -> None:
    parameters = runs[name].parameters

    assert parameters["ranking_weights"] == SIGNAL_WEIGHTS
    assert parameters["ranking_onset_scale_seconds"] == ONSET_SCALE_SECONDS


def test_downstream_services_cannot_be_told_apart_without_traces(runs: dict[str, Run]) -> None:
    # A KNOWN LIMIT. Without trace ids the two services that only copied the failure are
    # separated by a second or two of timing, which is too little to mean anything.
    (ranked,) = runs["storage_outage.log"].hypotheses
    second, third = ranked[1], ranked[2]

    assert {second["service"], third["service"]} == {"ingest.Writer", "scheduler.Scheduler"}
    assert abs(second["score"] - third["score"]) < 0.01


@pytest.mark.parametrize("name", ["bad_deploy.jsonl", "db_timeout.jsonl"])
def test_noise_gets_a_little_trace_credit_but_ranks_lower(runs: dict[str, Run], name: str) -> None:
    # A KNOWN LIMIT. A few failing requests start at the background `Card declined` noise of
    # `payments`, so it gets some trace credit. It stays far below the cause.
    (ranked,) = runs[name].hypotheses
    payments = next(item for item in ranked if item["service"] == "payments")
    trace = next(signal for signal in payments["evidence"] if signal["signal"] == "trace_first")

    assert payments["rank"] > 1
    assert trace["value"] > 0
