"""Templates: give every log entry of an upload a message template, and count them."""

from collections import Counter
from typing import NamedTuple

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.db.models.log_entry import LogEntry
from app.db.models.log_template import LogTemplate
from app.logtemplates.extract import extract_template, template_hash

# Entries read and updated per round trip.
CHUNK_SIZE = 5000
# A safety limit. A log where almost every message is different would otherwise create
# millions of templates. Templates beyond this limit share one "overflow" template.
MAX_TEMPLATES = 5000
OVERFLOW_TEXT = "<too many different messages>"


class TemplateResult(NamedTuple):
    entries: int  # entries that got a template
    templates: int  # templates in use (the overflow template counts as one)


def read_chunk(session: Session, upload_id: int, after_id: int) -> list[tuple[int, str]]:
    """The next entries of an upload (id and message), in id order.

    Reading by "id greater than the last one" avoids keeping a cursor open while we update.
    """
    query = (
        select(LogEntry.id, LogEntry.message)
        .where(LogEntry.upload_id == upload_id, LogEntry.id > after_id)
        .order_by(LogEntry.id)
        .limit(CHUNK_SIZE)
    )
    return [(row.id, row.message) for row in session.execute(query)]


def add_template(session: Session, upload_id: int, text: str) -> int:
    """Create a template row and return its id."""
    row = LogTemplate(
        upload_id=upload_id, template_hash=template_hash(text), template_text=text, occurrences=0
    )
    session.add(row)
    session.flush()  # gives the row its id without ending the transaction
    return row.id


def assign_templates(session: Session, upload_id: int) -> TemplateResult:
    """Set template_id on every entry of the upload and fill the log_templates table.

    Templates saved earlier for this upload are replaced, so running it again is safe.
    """
    session.execute(delete(LogTemplate).where(LogTemplate.upload_id == upload_id))
    session.commit()

    ids_by_hash: dict[str, int] = {}
    counts: Counter[int] = Counter()
    overflow_id: int | None = None
    entries = 0
    last_id = 0

    while chunk := read_chunk(session, upload_id, last_id):
        updates = []
        for entry_id, message in chunk:
            text = extract_template(message)
            digest = template_hash(text)
            template_id = ids_by_hash.get(digest)

            if template_id is None:
                if len(ids_by_hash) < MAX_TEMPLATES:
                    template_id = add_template(session, upload_id, text)
                    ids_by_hash[digest] = template_id
                else:
                    if overflow_id is None:
                        overflow_id = add_template(session, upload_id, OVERFLOW_TEXT)
                    template_id = overflow_id

            counts[template_id] += 1
            updates.append({"id": entry_id, "template_id": template_id})

        session.execute(update(LogEntry), updates)  # bulk update by primary key
        session.commit()
        entries += len(chunk)
        last_id = chunk[-1][0]

    if counts:
        rows = [{"id": template_id, "occurrences": count} for template_id, count in counts.items()]
        session.execute(update(LogTemplate), rows)
    session.commit()
    return TemplateResult(entries=entries, templates=len(counts))
