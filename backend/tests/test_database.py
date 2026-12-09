"""Tests for the database setup and the Upload model."""

from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import StatementError
from sqlalchemy.orm import Session

from app.db.models import Upload


def make_upload(**changes: object) -> Upload:
    """Helper: an Upload with sensible values. Pass keyword arguments to change any of them."""
    values = {
        "filename": "shop.jsonl",
        "stored_path": "data/uploads/abc123.jsonl",
        "size_bytes": 1234,
        "sha256": "a" * 64,
    }
    values.update(changes)
    return Upload(**values)


def test_wal_mode_is_on(db_session: Session) -> None:
    mode = db_session.execute(text("PRAGMA journal_mode")).scalar()

    assert mode == "wal"


def test_foreign_keys_are_on(db_session: Session) -> None:
    enabled = db_session.execute(text("PRAGMA foreign_keys")).scalar()

    assert enabled == 1


def test_can_save_and_load_an_upload(db_session: Session) -> None:
    db_session.add(make_upload(filename="my_logs.csv", size_bytes=999))
    db_session.commit()

    loaded = db_session.query(Upload).one()

    assert loaded.id == 1
    assert loaded.filename == "my_logs.csv"
    assert loaded.size_bytes == 999


def test_defaults_are_applied(db_session: Session) -> None:
    upload = make_upload()
    db_session.add(upload)
    db_session.commit()
    db_session.refresh(upload)  # reload the row from the database

    assert upload.status == "stored"
    assert upload.source_timezone == "UTC"
    assert upload.format is None
    assert upload.created_at.tzinfo is not None


def test_datetimes_come_back_as_utc(db_session: Session) -> None:
    # 15:30 in India (UTC+05:30) is 10:00 in UTC.
    india = timezone(timedelta(hours=5, minutes=30))
    upload = make_upload(created_at=datetime(2026, 3, 1, 15, 30, tzinfo=india))
    db_session.add(upload)
    db_session.commit()
    db_session.refresh(upload)  # reload the row from the database

    assert upload.created_at == datetime(2026, 3, 1, 10, 0, tzinfo=UTC)
    assert upload.created_at.utcoffset() == timedelta(0)


def test_naive_datetimes_are_rejected(db_session: Session) -> None:
    upload = make_upload(created_at=datetime(2026, 3, 1, 10, 0))  # no timezone

    db_session.add(upload)
    with pytest.raises(StatementError):
        db_session.commit()
