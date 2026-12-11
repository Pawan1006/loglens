"""Message templates on the real sample logs, checked against numbers we have looked at."""

import hashlib
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models.log_entry import LogEntry
from app.db.models.log_template import LogTemplate
from app.db.models.upload import Upload
from app.services.ingest import ingest_upload
from app.services.templates import assign_templates

SAMPLES = Path(__file__).resolve().parents[2] / "datasets" / "samples"


def templates_of_sample(session: Session, filename: str) -> tuple[Upload, list[LogTemplate]]:
    """Ingest one sample file, assign templates, and return the upload and its templates."""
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
    assign_templates(session, upload.id)
    query = select(LogTemplate).where(LogTemplate.upload_id == upload.id)
    return upload, list(session.scalars(query))


@pytest.mark.parametrize(
    ("filename", "entries", "template_count", "pattern", "pattern_entries"),
    [
        ("bad_deploy.jsonl", 2655, 19, "Unexpected null value", 18),
        ("db_timeout.jsonl", 2806, 23, "Connection timeout after", 82),
        ("memory_leak.jsonl", 2820, 18, "Garbage collection pause", 55),
        ("normal_baseline.jsonl", 2676, 15, None, 0),
        ("storage_outage.log", 2084, 14, "Upload failed after", 37),
    ],
)
def test_the_templates_match_the_report(
    db_session: Session,
    filename: str,
    entries: int,
    template_count: int,
    pattern: str | None,
    pattern_entries: int,
) -> None:
    upload, rows = templates_of_sample(db_session, filename)

    assert len(rows) == template_count
    assert sum(row.occurrences for row in rows) == entries
    without_template = db_session.scalar(
        select(func.count())
        .select_from(LogEntry)
        .where(LogEntry.upload_id == upload.id, LogEntry.template_id.is_(None))
    )
    assert without_template == 0
    if pattern is not None:
        matching = [row for row in rows if pattern in row.template_text]
        assert [row.occurrences for row in matching] == [pattern_entries]  # the root cause


def test_a_plain_word_that_varies_stays_in_the_template(db_session: Session) -> None:
    """The rules cannot know that 'books' or 'toys' is a variable. Clustering merges these."""
    _, rows = templates_of_sample(db_session, "bad_deploy.jsonl")

    categories = [r for r in rows if r.template_text.startswith("Loading products for category ")]
    assert len(categories) >= 4
