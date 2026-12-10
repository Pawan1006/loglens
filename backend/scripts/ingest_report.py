"""Developer tool: ingest sample files into a throwaway database and print a summary.

Run from the backend folder:
    python -m scripts.ingest_report ..\\datasets\\samples
    python -m scripts.ingest_report ..\\datasets\\samples Asia/Kolkata   (optional timezone)

It never touches the real database: it uses a temporary SQLite file that is deleted at the end.
"""

import sys
import tempfile
import time
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

# Importing the models package makes sure every table is known to Base.
from app.db import models  # noqa: F401
from app.db.base import Base
from app.db.models.log_entry import LogEntry
from app.db.models.parse_error import ParseError
from app.db.models.upload import Upload
from app.db.session import create_db_engine, create_session_factory
from app.services.ingest import ingest_upload

TOP_SERVICES = 12


def find_logs(folder: Path) -> list[Path]:
    """Every file in the folder except the answer keys (*.labels.json)."""
    return sorted(
        path
        for path in folder.iterdir()
        if path.is_file() and not path.name.endswith(".labels.json")
    )


def report(session: Session, path: Path, timezone: str) -> None:
    """Ingest one file and print what ended up in the database."""
    upload = Upload(
        filename=path.name,
        stored_path=path.name,
        size_bytes=path.stat().st_size,
        sha256="0" * 64,
        source_timezone=timezone,
    )
    session.add(upload)
    session.commit()

    started = time.perf_counter()
    result = ingest_upload(session, upload.id, path)
    seconds = time.perf_counter() - started

    print("=" * 78)
    print(f"{path.name}   ({path.stat().st_size:,} bytes)")
    print(f"format={result.format}  status={result.status}  seconds={seconds:.2f}")
    print(f"entries={result.entries}  problems={result.problems} (stored {result.problems_stored})")

    mine = LogEntry.upload_id == upload.id

    first, last = session.execute(
        select(func.min(LogEntry.timestamp), func.max(LogEntry.timestamp)).where(mine)
    ).one()
    print(f"time range: {first}  ->  {last}")

    levels = session.execute(
        select(LogEntry.level, func.count()).where(mine).group_by(LogEntry.level)
    ).all()
    print("levels:", dict(sorted(levels)))

    services = session.execute(
        select(LogEntry.service, func.count())
        .where(mine)
        .group_by(LogEntry.service)
        .order_by(func.count().desc())
        .limit(TOP_SERVICES)
    ).all()
    print(f"top services: {dict(services)}")

    traces = session.execute(select(func.count(func.distinct(LogEntry.trace_id))).where(mine))
    print("distinct trace ids:", traces.scalar_one())

    problems = session.scalars(
        select(ParseError).where(ParseError.upload_id == upload.id).limit(3)
    ).all()
    for problem in problems:
        print(
            f"problem at line {problem.line_number}: {problem.reason} | {problem.raw_sample[:100]}"
        )

    rows = session.scalars(select(LogEntry).where(mine).order_by(LogEntry.line_number).limit(2))
    for row in rows:
        print(
            f"entry {row.line_number}: {row.level} {row.service} | {row.message[:70]} | {row.extra}"
        )

    labels = path.parent / f"{path.stem}.labels.json"
    if labels.exists():
        print("--- answer key ---")
        print(labels.read_text(encoding="utf-8"))


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python -m scripts.ingest_report <folder> [timezone]")
        return

    folder = Path(sys.argv[1])
    timezone = sys.argv[2] if len(sys.argv) > 2 else "UTC"

    with tempfile.TemporaryDirectory() as temp_dir:
        engine = create_db_engine("sqlite:///" + (Path(temp_dir) / "report.db").as_posix())
        Base.metadata.create_all(engine)
        with create_session_factory(engine)() as session:
            for path in find_logs(folder):
                report(session, path, timezone)
        engine.dispose()  # close the database file, so the temp folder can be deleted


if __name__ == "__main__":
    main()
