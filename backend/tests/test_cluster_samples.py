"""Tests that cluster the five sample logs (the real generated data).

Every number here was read from a real cluster_report run, not guessed.
The comments say what each fact means for the next milestones.
"""

import hashlib
from pathlib import Path
from typing import NamedTuple

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models.cluster_template import ClusterTemplate
from app.db.models.error_cluster import ErrorCluster
from app.db.models.log_entry import LogEntry
from app.db.models.log_template import LogTemplate
from app.db.models.upload import Upload
from app.services import clusters, jobs, templates
from app.services.ingest import ingest_upload

SAMPLES = Path(__file__).resolve().parents[2] / "datasets" / "samples"

ALL_SAMPLES = [
    "bad_deploy.jsonl",
    "db_timeout.jsonl",
    "memory_leak.jsonl",
    "normal_baseline.jsonl",
    "storage_outage.log",
]

# (sample, text of the answer key's root-cause pattern, entries of that kind)
ROOT_CAUSES = [
    ("bad_deploy.jsonl", "Unexpected null value", 18),
    ("db_timeout.jsonl", "Connection timeout after", 82),
    ("memory_leak.jsonl", "Garbage collection pause", 55),
    ("storage_outage.log", "Upload failed after", 37),
]

# The three clusters of the healthy log: background noise.
BACKGROUND = {
    "POST /api/orders completed status=<VAL> in <NUM> ms",
    "Card declined for order <NUM>",
    "Slow query: <NUM> ms (table=<VAL>)",
}


class Found(NamedTuple):
    """One stored cluster, in a form that is easy to check."""

    size: int
    texts: list[str]  # the templates in the cluster


class Run(NamedTuple):
    upload_id: int
    found: list[Found]  # the biggest cluster first


def cluster_sample(session: Session, filename: str) -> Run:
    """Ingest one sample log, find its templates, cluster them, and read the clusters back."""
    path = SAMPLES / filename
    upload = Upload(
        filename=filename,
        stored_path=filename,
        size_bytes=path.stat().st_size,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
    )
    session.add(upload)
    session.commit()
    ingest_upload(session, upload.id, path)
    templates.assign_templates(session, upload.id)
    job = jobs.create_job(session, upload.id)
    clusters.save_clusters(session, job)

    stored = session.scalars(
        select(ErrorCluster).where(ErrorCluster.job_id == job.id).order_by(ErrorCluster.id)
    ).all()
    found = []
    for cluster in stored:
        texts = session.scalars(
            select(LogTemplate.template_text)
            .join(ClusterTemplate, ClusterTemplate.template_id == LogTemplate.id)
            .where(ClusterTemplate.cluster_id == cluster.id)
            .order_by(LogTemplate.id)
        ).all()
        found.append(Found(cluster.size, list(texts)))
    return Run(upload.id, found)


def containing(found: list[Found], pattern: str) -> list[Found]:
    """The clusters that have a template with this text in it."""
    return [group for group in found if any(pattern in text for text in group.texts)]


@pytest.mark.parametrize(("filename", "pattern", "entries"), ROOT_CAUSES)
def test_the_root_cause_is_one_clean_cluster(
    db_session: Session, filename: str, pattern: str, entries: int
) -> None:
    found = cluster_sample(db_session, filename).found

    matching = containing(found, pattern)

    assert len(matching) == 1
    assert len(matching[0].texts) == 1  # not merged with any other template
    assert matching[0].size == entries


def test_the_product_variants_become_one_cluster(db_session: Session) -> None:
    found = cluster_sample(db_session, "db_timeout.jsonl").found

    matching = containing(found, "Failed to load products for category")

    assert len(matching) == 1
    assert len(matching[0].texts) == 5  # kitchen, phones, shoes, books and one more category
    assert all(text.startswith("Failed to load products") for text in matching[0].texts)
    assert matching[0].size == 64


def test_a_warning_only_root_cause_is_the_largest_cluster(db_session: Session) -> None:
    found = cluster_sample(db_session, "memory_leak.jsonl").found

    biggest = found[0]  # clusters are stored biggest first

    assert biggest.texts == ["Garbage collection pause <NUM> ms (heap usage <NUM>%)"]
    assert biggest.size == 55
    assert found[1].size < biggest.size


def test_a_healthy_log_still_has_background_clusters(db_session: Session) -> None:
    found = cluster_sample(db_session, "normal_baseline.jsonl").found

    assert len(found) == 3
    assert {text for group in found for text in group.texts} == BACKGROUND


@pytest.mark.parametrize(
    "filename",
    ["normal_baseline.jsonl", "bad_deploy.jsonl", "db_timeout.jsonl", "memory_leak.jsonl"],
)
def test_card_declined_noise_is_its_own_cluster(db_session: Session, filename: str) -> None:
    # The same background noise is in the healthy log and in the incidents: M10 must discount it.
    found = cluster_sample(db_session, filename).found

    matching = containing(found, "Card declined")

    assert len(matching) == 1
    assert matching[0].texts == ["Card declined for order <NUM>"]


@pytest.mark.parametrize(
    ("filename", "pattern"),
    [
        ("db_timeout.jsonl", "Connection timeout after"),
        ("storage_outage.log", "Upload failed after"),
    ],
)
def test_cluster_size_alone_cannot_find_the_root_cause(
    db_session: Session, filename: str, pattern: str
) -> None:
    # A known limit that M10 has to solve with timing and services. If a later change makes
    # this fail, that is good news: check it, then update or delete this test on purpose.
    found = cluster_sample(db_session, filename).found
    cause = containing(found, pattern)[0]

    same_size = [group for group in found if group.size == cause.size]

    assert len(same_size) > 1


@pytest.mark.parametrize("filename", ALL_SAMPLES)
def test_every_problem_entry_is_in_exactly_one_cluster(db_session: Session, filename: str) -> None:
    run = cluster_sample(db_session, filename)

    problem_entries = db_session.scalar(
        select(func.count(LogEntry.id)).where(
            LogEntry.upload_id == run.upload_id,
            LogEntry.level.in_(clusters.PROBLEM_LEVELS),
        )
    )
    problem_templates = clusters.read_problem_templates(db_session, run.upload_id)
    links = db_session.scalar(select(func.count()).select_from(ClusterTemplate))

    assert sum(group.size for group in run.found) == problem_entries  # nothing lost or doubled
    assert links == len(problem_templates)  # every template is in one cluster
