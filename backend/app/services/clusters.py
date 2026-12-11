"""Clusters: group the templates of warnings and errors into error clusters and store them."""

from collections import defaultdict
from datetime import UTC, datetime
from typing import NamedTuple

from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from app.clustering.agglomerative import DEFAULT_DISTANCE_THRESHOLD, cluster_texts
from app.db.models.analysis_job import AnalysisJob
from app.db.models.cluster_template import ClusterTemplate
from app.db.models.error_cluster import ErrorCluster
from app.db.models.log_entry import LogEntry
from app.db.models.log_template import LogTemplate

ALGORITHM_NAME = "agglomerative"

# Only templates that have entries of these levels are clustered.
PROBLEM_LEVELS = ("WARNING", "ERROR", "CRITICAL")

# Clustering compares every template with every other one, so its cost grows with the square
# of the number of templates. Templates beyond this many (the least frequent ones) stay alone.
MAX_CLUSTERED = 2000


class ProblemTemplate(NamedTuple):
    """A template that has warning or error entries, and what those entries look like."""

    template_id: int
    text: str
    count: int  # entries at a problem level
    first_seen: datetime
    last_seen: datetime


def as_utc(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def read_problem_templates(session: Session, upload_id: int) -> list[ProblemTemplate]:
    """Templates with warning or error entries, the most frequent first."""
    query = (
        select(
            LogTemplate.id,
            LogTemplate.template_text,
            func.count(LogEntry.id),
            func.min(LogEntry.timestamp),
            func.max(LogEntry.timestamp),
        )
        .join(LogEntry, LogEntry.template_id == LogTemplate.id)
        .where(LogTemplate.upload_id == upload_id, LogEntry.level.in_(PROBLEM_LEVELS))
        .group_by(LogTemplate.id, LogTemplate.template_text)
    )
    problems = [
        ProblemTemplate(template_id, text, count, as_utc(first), as_utc(last))
        for template_id, text, count, first, last in session.execute(query)
    ]
    problems.sort(key=lambda problem: (-problem.count, problem.template_id))
    return problems


def label_templates(problems: list[ProblemTemplate], threshold: float) -> list[int]:
    """One cluster number per template. Templates beyond MAX_CLUSTERED stay alone."""
    head = problems[:MAX_CLUSTERED]
    labels = cluster_texts([problem.text for problem in head], threshold)
    first_free = max(labels, default=-1) + 1
    return labels + list(range(first_free, first_free + len(problems) - len(head)))


def save_clusters(
    session: Session, job: AnalysisJob, threshold: float = DEFAULT_DISTANCE_THRESHOLD
) -> int:
    """Cluster the problem templates of the job's upload and save the clusters.

    Returns the number of clusters. Clusters saved earlier for this job are replaced.
    """
    problems = read_problem_templates(session, job.upload_id)
    labels = label_templates(problems, threshold)

    groups: dict[int, list[ProblemTemplate]] = defaultdict(list)
    for problem, label in zip(problems, labels, strict=True):
        groups[label].append(problem)  # members stay in "most frequent first" order

    # The biggest cluster first, so it gets the lowest id.
    ordered = sorted(
        groups.values(),
        key=lambda members: (-sum(member.count for member in members), members[0].template_id),
    )

    session.execute(delete(ErrorCluster).where(ErrorCluster.job_id == job.id))
    for members in ordered:
        cluster = ErrorCluster(
            job_id=job.id,
            algorithm=ALGORITHM_NAME,
            representative_text=members[0].text,
            size=sum(member.count for member in members),
            first_seen=min(member.first_seen for member in members),
            last_seen=max(member.last_seen for member in members),
        )
        session.add(cluster)
        session.flush()  # gives the cluster its id
        links = [
            {"cluster_id": cluster.id, "template_id": member.template_id} for member in members
        ]
        session.execute(insert(ClusterTemplate), links)
    session.commit()
    return len(ordered)
