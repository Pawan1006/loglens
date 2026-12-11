"""Tests that run the whole pipeline on the five sample logs and check the incidents.

Every fact here was read from a real correlation_report run, not guessed. The pipeline runs
once per sample (see the `runs` fixture), so these tests stay fast.
"""

import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.db import models  # noqa: F401  (importing registers every table)
from app.db.base import Base
from app.db.models.incident import Incident
from app.db.models.upload import Upload
from app.db.session import create_session_factory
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
TRACED_SAMPLES = ["bad_deploy.jsonl", "db_timeout.jsonl", "memory_leak.jsonl"]


class Found(NamedTuple):
    """One stored incident, read into plain values."""

    start: datetime
    end: datetime
    services: list[str]
    evidence: dict[str, Any]


def key_of(name: str) -> dict[str, Any]:
    """The answer key of the sample's incident."""
    labels = json.loads((SAMPLES / name).with_suffix(".labels.json").read_text(encoding="utf-8"))
    return labels["incidents"][0]


def run_sample(engine: Engine, factory: sessionmaker, data_dir: Path, name: str) -> list[Found]:
    """Run the real pipeline (every worker stage) on one sample and read the incidents back."""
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
        return [
            Found(
                incident.start_time,
                incident.end_time,
                list(incident.affected_services or []),
                incident.evidence,
            )
            for incident in session.scalars(query.order_by(Incident.start_time, Incident.id))
        ]


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, list[Found]]:
    """The incidents of each sample, from one pipeline run per sample."""
    data_dir = tmp_path_factory.mktemp("samples")
    (data_dir / "uploads").mkdir()
    engine = create_engine(f"sqlite:///{(data_dir / 'samples.db').as_posix()}")
    Base.metadata.create_all(engine)
    factory = create_session_factory(engine)
    results = {name: run_sample(engine, factory, data_dir, name) for name in ALL_SAMPLES}
    engine.dispose()
    return results


def test_a_healthy_log_has_no_incidents(runs: dict[str, list[Found]]) -> None:
    assert runs["normal_baseline.jsonl"] == []


@pytest.mark.parametrize("name", INCIDENT_SAMPLES)
def test_one_incident_that_overlaps_the_answer_key_window(
    runs: dict[str, list[Found]], name: str
) -> None:
    key = key_of(name)

    assert len(runs[name]) == 1
    incident = runs[name][0]
    assert incident.start < datetime.fromisoformat(key["end"])
    assert incident.end > datetime.fromisoformat(key["start"])


@pytest.mark.parametrize("name", INCIDENT_SAMPLES)
def test_the_root_cause_service_is_in_the_incident(runs: dict[str, list[Found]], name: str) -> None:
    (incident,) = runs[name]

    assert key_of(name)["root_cause_service"] in incident.services


@pytest.mark.parametrize("name", INCIDENT_SAMPLES)
def test_the_root_cause_cluster_is_attached_with_all_its_entries(
    runs: dict[str, list[Found]], name: str
) -> None:
    (incident,) = runs[name]
    pattern = key_of(name)["root_cause_pattern"]

    matching = [c for c in incident.evidence["clusters"] if pattern in c["text"]]

    assert len(matching) == 1
    assert matching[0]["share"] == 1.0  # every entry of the cluster lies inside the incident


@pytest.mark.parametrize("name", TRACED_SAMPLES)
def test_traces_point_at_the_root_cause_service(runs: dict[str, list[Found]], name: str) -> None:
    (incident,) = runs[name]

    first_service = incident.evidence["traces"]["first_service"]

    assert first_service[0]["service"] == key_of(name)["root_cause_service"]


def test_a_log_without_trace_ids_has_no_trace_evidence(runs: dict[str, list[Found]]) -> None:
    (incident,) = runs["storage_outage.log"]

    traces = incident.evidence["traces"]

    assert traces["traces_with_problems"] == 0
    assert traces["first_service"] == []


@pytest.mark.parametrize("name", ["bad_deploy.jsonl", "db_timeout.jsonl", "storage_outage.log"])
def test_flagged_services_cannot_be_ordered_by_anomaly_time(
    runs: dict[str, list[Found]], name: str
) -> None:
    # A KNOWN LIMIT. Windows are one minute wide, so every service flagged in the incident has
    # the same first-anomaly time. The order of `affected_services` is not evidence, and M10
    # must use entry-level timing and traces instead.
    (incident,) = runs[name]

    times = {row["first_anomaly"] for row in incident.evidence["services"] if row["first_anomaly"]}

    assert times == {"2026-03-01T10:05:00.000Z"}


@pytest.mark.parametrize("name", ["bad_deploy.jsonl", "db_timeout.jsonl", "memory_leak.jsonl"])
def test_background_noise_is_attached_too(runs: dict[str, list[Found]], name: str) -> None:
    # A KNOWN LIMIT. `Card declined` also happens in the healthy log, yet it is attached to the
    # incident. Attaching a cluster does not mean it is a cause: M10 must discount noise.
    (incident,) = runs[name]

    texts = [cluster["text"] for cluster in incident.evidence["clusters"]]

    assert "Card declined for order <NUM>" in texts
