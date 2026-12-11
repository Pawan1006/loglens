"""Tests for storing message templates, and for the templates stage of the worker."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.log_entry import LogEntry
from app.db.models.log_template import LogTemplate
from app.db.models.metric_window import MetricWindow
from app.db.models.upload import Upload
from app.db.session import create_session_factory
from app.services import features, jobs, templates, worker

START = datetime(2026, 3, 1, 10, 0, tzinfo=UTC)


def make_upload(session: Session, stored_path: str = "uploads/t.upload") -> Upload:
    upload = Upload(filename="t.log", stored_path=stored_path, size_bytes=1, sha256="0" * 64)
    session.add(upload)
    session.commit()
    return upload


def add_entry(session: Session, upload: Upload, second: int, message: str) -> None:
    session.add(
        LogEntry(
            upload_id=upload.id,
            line_number=1,
            timestamp=START + timedelta(seconds=second),
            level="INFO",
            service="api",
            message=message,
        )
    )
    session.commit()


def templates_of(session: Session, upload: Upload) -> list[LogTemplate]:
    query = select(LogTemplate).where(LogTemplate.upload_id == upload.id)
    return list(session.scalars(query.order_by(LogTemplate.id)))


def entries_of(session: Session, upload: Upload) -> list[LogEntry]:
    query = select(LogEntry).where(LogEntry.upload_id == upload.id)
    return list(session.scalars(query.order_by(LogEntry.id)))


def test_every_entry_gets_a_template_and_the_occurrences_are_counted(
    db_session: Session,
) -> None:
    upload = make_upload(db_session)
    add_entry(db_session, upload, 1, "Timeout after 5 ms")
    add_entry(db_session, upload, 2, "Timeout after 7 ms")
    add_entry(db_session, upload, 3, "Started")

    result = templates.assign_templates(db_session, upload.id)

    assert result == templates.TemplateResult(entries=3, templates=2)
    rows = {row.template_text: row for row in templates_of(db_session, upload)}
    assert set(rows) == {"Timeout after <NUM> ms", "Started"}
    assert rows["Timeout after <NUM> ms"].occurrences == 2
    assert rows["Started"].occurrences == 1
    assert len(rows["Started"].template_hash) == 64
    first, second, third = entries_of(db_session, upload)
    assert first.template_id == second.template_id == rows["Timeout after <NUM> ms"].id
    assert third.template_id == rows["Started"].id


def test_running_again_replaces_the_templates(db_session: Session) -> None:
    upload = make_upload(db_session)
    add_entry(db_session, upload, 1, "Timeout after 5 ms")
    add_entry(db_session, upload, 2, "Started")
    templates.assign_templates(db_session, upload.id)

    templates.assign_templates(db_session, upload.id)

    rows = templates_of(db_session, upload)
    assert len(rows) == 2
    assert {entry.template_id for entry in entries_of(db_session, upload)} == {r.id for r in rows}


def test_only_the_entries_of_the_given_upload_are_changed(db_session: Session) -> None:
    upload = make_upload(db_session)
    other = make_upload(db_session)
    add_entry(db_session, upload, 1, "Started")
    add_entry(db_session, other, 1, "Started")

    templates.assign_templates(db_session, upload.id)

    assert templates_of(db_session, other) == []
    assert entries_of(db_session, other)[0].template_id is None


def test_too_many_templates_share_an_overflow_template(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    upload = make_upload(db_session)
    for index, word in enumerate(["alpha", "beta", "gamma", "delta"]):
        add_entry(db_session, upload, index, word)
    monkeypatch.setattr(templates, "MAX_TEMPLATES", 2)

    templates.assign_templates(db_session, upload.id)

    rows = templates_of(db_session, upload)
    assert [row.template_text for row in rows] == ["alpha", "beta", templates.OVERFLOW_TEXT]
    assert [row.occurrences for row in rows] == [1, 1, 2]


def test_reading_in_small_chunks_gives_the_same_result(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    upload = make_upload(db_session)
    for index in range(5):
        add_entry(db_session, upload, index, f"Job {index} started")
    monkeypatch.setattr(templates, "CHUNK_SIZE", 2)  # five entries mean three chunks

    result = templates.assign_templates(db_session, upload.id)

    assert result == templates.TemplateResult(entries=5, templates=1)
    assert templates_of(db_session, upload)[0].occurrences == 5
    assert len({entry.template_id for entry in entries_of(db_session, upload)}) == 1


def test_windows_count_the_templates_seen_for_the_first_time(db_session: Session) -> None:
    upload = make_upload(db_session)
    add_entry(db_session, upload, 10, "Started")  # minute 0: first time
    add_entry(db_session, upload, 40, "Started")  # minute 0: not new
    add_entry(db_session, upload, 130, "Failed after 5 ms")  # minute 2: first time
    add_entry(db_session, upload, 160, "Failed after 9 ms")  # minute 2: same template, not new
    job = jobs.create_job(db_session, upload.id)
    templates.assign_templates(db_session, upload.id)

    features.save_windows(db_session, job, 60)

    query = select(MetricWindow).where(MetricWindow.job_id == job.id)
    rows = db_session.scalars(query.order_by(MetricWindow.window_start))
    assert [(row.window_start.minute, row.new_template_count) for row in rows] == [
        (0, 1),
        (1, 0),
        (2, 1),
    ]


def test_the_templates_stage_runs_in_the_pipeline(db_session: Session, tmp_path: Path) -> None:
    lines = [
        {"timestamp": "2026-03-01T12:00:10Z", "service": "api", "message": "Timeout after 5 ms"},
        {"timestamp": "2026-03-01T12:00:20Z", "service": "api", "message": "Timeout after 9 ms"},
        {"timestamp": "2026-03-01T12:00:30Z", "service": "api", "message": "Started"},
    ]
    data_dir = tmp_path / "data"
    (data_dir / "uploads").mkdir(parents=True)
    text = "\n".join(json.dumps(line) for line in lines) + "\n"
    (data_dir / "uploads" / "t.upload").write_text(text, encoding="utf-8")
    upload = make_upload(db_session)
    job = jobs.create_job(db_session, upload.id)

    worker.process_next_job(create_session_factory(db_session.get_bind()), data_dir)

    db_session.refresh(job)
    assert job.status == "completed"
    assert sorted(row.occurrences for row in templates_of(db_session, upload)) == [1, 2]
    assert all(entry.template_id is not None for entry in entries_of(db_session, upload))
    windows = db_session.scalars(select(MetricWindow).where(MetricWindow.job_id == job.id))
    assert sum(row.new_template_count for row in windows) == 2
