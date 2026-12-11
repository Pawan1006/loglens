"""Dev tool: show the message templates found in each sample log.

Run from the backend folder:
    python -m scripts.template_report "..\\datasets\\samples"

It uses a throwaway in-memory database, so nothing in your real data folder changes.
"""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db import models  # noqa: F401  (importing registers every table)
from app.db.base import Base
from app.db.models.log_entry import LogEntry
from app.db.models.upload import Upload
from app.logtemplates.extract import extract_template
from app.services.ingest import ingest_upload

SAMPLE_SUFFIXES = {".jsonl", ".log"}
TOP = 12  # templates listed in the top list
MAX_ERROR_TEMPLATES = 20  # templates listed for error entries


def count_templates(path: Path) -> tuple[int, Counter, dict[str, Counter]]:
    """Return (entries, entries per template, levels per template)."""
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    per_template: Counter = Counter()
    levels: dict[str, Counter] = defaultdict(Counter)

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

        query = select(LogEntry.message, LogEntry.level).where(LogEntry.upload_id == upload.id)
        entries = 0
        for message, level in session.execute(query.execution_options(yield_per=10_000)):
            template = extract_template(message)
            per_template[template] += 1
            levels[template][level] += 1
            entries += 1
    return entries, per_template, levels


def describe_levels(counter: Counter) -> str:
    """Like I:2000 W:5 E:3 (first letter of the level and how many)."""
    return " ".join(f"{level[0]}:{count}" for level, count in sorted(counter.items()))


def root_cause_pattern(path: Path) -> str | None:
    labels = json.loads(path.with_suffix(".labels.json").read_text(encoding="utf-8"))
    return labels["incidents"][0]["root_cause_pattern"] if labels["incidents"] else None


def report(path: Path) -> None:
    entries, per_template, levels = count_templates(path)
    print(f"\n=== {path.name} ===")
    print(f"entries: {entries}, distinct templates: {len(per_template)}")

    pattern = root_cause_pattern(path)
    if pattern:
        matches = [t for t in per_template if pattern in t]
        matched_entries = sum(per_template[t] for t in matches)
        print(
            f"root cause pattern '{pattern}': in {len(matches)} templates, {matched_entries} entries"
        )
        for template in matches[:5]:
            print(
                f"    {per_template[template]:>5}  {describe_levels(levels[template])}  {template}"
            )

    print(f"top {TOP} templates:")
    for template, count in per_template.most_common(TOP):
        print(f"  {count:>5}  {describe_levels(levels[template]):<14} {template}")

    error_templates = [
        (template, counter)
        for template, counter in levels.items()
        if counter.get("ERROR") or counter.get("CRITICAL")
    ]
    error_templates.sort(key=lambda item: -per_template[item[0]])
    print(f"templates that have ERROR entries: {len(error_templates)}")
    for template, counter in error_templates[:MAX_ERROR_TEMPLATES]:
        print(f"  {per_template[template]:>5}  {describe_levels(counter):<14} {template}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Show message templates of sample logs.")
    parser.add_argument("folder", type=Path, help="folder with sample log files")
    arguments = parser.parse_args()

    for path in sorted(p for p in arguments.folder.iterdir() if p.suffix in SAMPLE_SUFFIXES):
        report(path)


if __name__ == "__main__":
    main()
