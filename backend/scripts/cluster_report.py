"""Dev tool: show the error clusters found in each sample log.

Run from the backend folder:
    python -m scripts.cluster_report "..\\datasets\\samples"

It uses a throwaway in-memory database, so nothing in your real data folder changes.
"""

import argparse
import hashlib
import json
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.clustering.agglomerative import DEFAULT_DISTANCE_THRESHOLD, cluster_texts
from app.db import models  # noqa: F401  (importing registers every table)
from app.db.base import Base
from app.db.models.cluster_template import ClusterTemplate
from app.db.models.error_cluster import ErrorCluster
from app.db.models.upload import Upload
from app.services.clusters import read_problem_templates, save_clusters
from app.services.ingest import ingest_upload
from app.services.jobs import create_job
from app.services.templates import assign_templates

SAMPLE_SUFFIXES = {".jsonl", ".log"}
THRESHOLDS = (0.3, 0.5, 0.7)  # shown to see how sensitive the result is
MAX_CLUSTERS_SHOWN = 10
MAX_MEMBERS_SHOWN = 4


def root_cause_pattern(path: Path) -> str | None:
    labels = json.loads(path.with_suffix(".labels.json").read_text(encoding="utf-8"))
    return labels["incidents"][0]["root_cause_pattern"] if labels["incidents"] else None


def report(path: Path) -> None:
    engine = create_engine("sqlite://")  # in memory, thrown away at the end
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
        assign_templates(session, upload.id)
        job = create_job(session, upload.id)

        problems = read_problem_templates(session, upload.id)
        by_id = {problem.template_id: problem for problem in problems}
        texts = [problem.text for problem in problems]
        counts = {t: len(set(cluster_texts(texts, t))) for t in THRESHOLDS}

        save_clusters(session, job, DEFAULT_DISTANCE_THRESHOLD)
        clusters = list(session.scalars(select(ErrorCluster).order_by(ErrorCluster.id)))
        links = session.execute(
            select(ClusterTemplate.cluster_id, ClusterTemplate.template_id)
        ).all()

    members: dict[int, list] = {}
    for cluster_id, template_id in links:
        members.setdefault(cluster_id, []).append(by_id[template_id])

    print(f"\n=== {path.name} ===")
    print(f"templates with warnings or errors: {len(problems)}")
    print("clusters by threshold: " + ", ".join(f"{t}: {n}" for t, n in counts.items()))

    pattern = root_cause_pattern(path)
    if pattern:
        for rank, cluster in enumerate(clusters, start=1):
            texts_in = [m.text for m in members[cluster.id]]
            if any(pattern in text for text in texts_in):
                print(
                    f"root cause pattern '{pattern}': cluster {cluster.id} "
                    f"(rank {rank} of {len(clusters)} by size, size {cluster.size}, "
                    f"{len(texts_in)} templates)"
                )
                others = [text for text in texts_in if pattern not in text]
                print(f"    merged with other templates: {others if others else 'none'}")

    print(f"clusters at threshold {DEFAULT_DISTANCE_THRESHOLD} (largest first):")
    for cluster in clusters[:MAX_CLUSTERS_SHOWN]:
        print(
            f"  #{cluster.id} size={cluster.size} templates={len(members[cluster.id])} "
            f"{cluster.first_seen:%H:%M:%S}-{cluster.last_seen:%H:%M:%S}"
        )
        for member in members[cluster.id][:MAX_MEMBERS_SHOWN]:
            print(f"      {member.count:>4}  {member.text}")
        hidden = len(members[cluster.id]) - MAX_MEMBERS_SHOWN
        if hidden > 0:
            print(f"      ... and {hidden} more templates")
    if len(clusters) > MAX_CLUSTERS_SHOWN:
        print(f"  ... and {len(clusters) - MAX_CLUSTERS_SHOWN} more clusters")


def main() -> None:
    parser = argparse.ArgumentParser(description="Show error clusters of sample logs.")
    parser.add_argument("folder", type=Path, help="folder with sample log files")
    arguments = parser.parse_args()

    for path in sorted(p for p in arguments.folder.iterdir() if p.suffix in SAMPLE_SUFFIXES):
        report(path)


if __name__ == "__main__":
    main()
