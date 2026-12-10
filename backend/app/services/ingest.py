"""Ingest: read a stored upload and save its entries and problems in the database.

This is the "do the job" layer. It uses the pure parsing code (detect, read, normalize,
redact) and writes the results with SQLAlchemy. It has no web code, so tests and the future
background worker can call it directly.
"""

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.db.models.log_entry import LogEntry
from app.db.models.parse_error import ParseError
from app.db.models.upload import Upload
from app.parsing.format_detection import detect_file_format
from app.parsing.normalize import make_context, normalize_records
from app.parsing.reader import read_records
from app.parsing.records import NormalizedEntry, ParseProblem

# Rows saved per commit. Large enough to be fast, small enough to keep memory low.
BATCH_SIZE = 1000

# At most this many problems are stored per upload; the rest are only counted.
MAX_STORED_PROBLEMS = 1000

# The parse_errors.reason column holds 200 characters.
MAX_REASON_CHARS = 200


@dataclass(frozen=True)
class IngestResult:
    """What happened, so the caller can report it."""

    upload_id: int
    format: str
    entries: int  # log entries saved
    problems: int  # every problem found
    problems_stored: int  # problems saved in parse_errors (the first MAX_STORED_PROBLEMS)
    status: str  # "ingested" or "failed"


def to_log_entry(upload_id: int, entry: NormalizedEntry) -> LogEntry:
    """Turn a normalized entry into a database row."""
    row = LogEntry(
        upload_id=upload_id,
        line_number=entry.line_number,
        timestamp=entry.timestamp,
        level=entry.level,
        service=entry.service,
        message=entry.message,
        trace_id=entry.trace_id,
    )
    # Only set "extra" when there is something. Setting None would store the JSON text
    # "null" instead of a real database NULL.
    if entry.extra is not None:
        row.extra = entry.extra
    return row


def to_parse_error(upload_id: int, problem: ParseProblem) -> ParseError:
    """Turn a parsing problem into a database row."""
    return ParseError(
        upload_id=upload_id,
        line_number=problem.line_number,
        reason=problem.reason[:MAX_REASON_CHARS],
        raw_sample=problem.raw_sample,
    )


def save_batch(session: Session, rows: list[LogEntry | ParseError]) -> None:
    """Save a group of rows with one commit."""
    if rows:
        session.add_all(rows)
        session.commit()


def store_file(session: Session, upload: Upload, path: Path) -> IngestResult:
    """Read the file and save everything in it. Called by ingest_upload."""
    detection = detect_file_format(path)
    upload.format = detection.format

    # Timestamps without a zone use the upload's source timezone. Syslog lines have no
    # year, so the upload time is used to guess it.
    context = make_context(upload.source_timezone, upload.created_at)

    batch: list[LogEntry | ParseError] = []
    entries = 0
    problems = 0
    problems_stored = 0

    for item in normalize_records(read_records(path, detection), context):
        if isinstance(item, NormalizedEntry):
            batch.append(to_log_entry(upload.id, item))
            entries += 1
        else:
            problems += 1
            if problems_stored < MAX_STORED_PROBLEMS:
                batch.append(to_parse_error(upload.id, item))
                problems_stored += 1

        if len(batch) >= BATCH_SIZE:
            save_batch(session, batch)
            batch = []

    if problems > problems_stored:
        # One summary row (line 0), so the real number of problems is not lost.
        batch.append(
            ParseError(
                upload_id=upload.id,
                line_number=0,
                reason=(
                    f"{problems - problems_stored} more problems were not stored "
                    f"(only the first {MAX_STORED_PROBLEMS} are kept)."
                ),
                raw_sample="",
            )
        )
    save_batch(session, batch)

    # A file where nothing could be read is a failure the user must see.
    upload.status = "ingested" if entries > 0 else "failed"
    session.commit()

    return IngestResult(
        upload_id=upload.id,
        format=detection.format,
        entries=entries,
        problems=problems,
        problems_stored=problems_stored,
        status=upload.status,
    )


def ingest_upload(session: Session, upload_id: int, path: Path) -> IngestResult:
    """Parse the file of an upload and save the result in the database.

    Raises ValueError if the upload does not exist. Any other error marks the upload as
    "failed" and is raised again, so the caller (later: the worker) can record it.
    """
    upload = session.get(Upload, upload_id)
    if upload is None:
        raise ValueError(f"Upload {upload_id} does not exist.")

    # Start clean, so running ingest twice (a retry) never leaves duplicate rows.
    session.execute(delete(LogEntry).where(LogEntry.upload_id == upload_id))
    session.execute(delete(ParseError).where(ParseError.upload_id == upload_id))
    upload.status = "ingesting"
    upload.format = None
    session.commit()

    try:
        return store_file(session, upload, path)
    except Exception:
        session.rollback()  # throw away the batch that was not saved yet
        upload.status = "failed"
        session.commit()
        raise
