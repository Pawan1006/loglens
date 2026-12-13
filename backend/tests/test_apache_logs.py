"""Tests for the Apache error log layouts (2.2 and 2.4)."""

from datetime import UTC, datetime

from app.parsing.normalize import make_context, normalize_record
from app.parsing.records import NormalizedEntry, RawRecord
from app.parsing.text_logs import detect_line_style, read_text

CONTEXT = make_context("UTC", datetime(2026, 12, 14, tzinfo=UTC))

APACHE_22 = [
    "[Thu Jun 09 06:07:04 2005] [notice] LDAP: Built with OpenLDAP LDAP SDK",
    "[Thu Jun 09 06:07:05 2005] [error] mod_jk child workerEnv in error state 6",
    "[Thu Jun 09 06:07:06 2005] [warn] a warning without a program name",
]
APACHE_24 = (
    "[Fri Sep 09 10:42:29.902022 2011] [core:error] [pid 35708:tid 4328636416] "
    "[client 72.15.99.187] File does not exist: /usr/local/apache2/htdocs/favicon.ico"
)


def first_record(lines: list[str]) -> RawRecord:
    record = next(iter(read_text(lines)))
    assert isinstance(record, RawRecord)
    return record


def test_the_apache_style_is_chosen_for_apache_lines() -> None:
    style = detect_line_style(APACHE_22)

    assert style is not None
    assert style.name == "apache"


def test_ordinary_iso_lines_do_not_become_apache_lines() -> None:
    style = detect_line_style(["2026-01-01 12:00:00 INFO api: started"] * 6)

    assert style is not None
    assert style.name == "iso"


def test_an_apache_22_line_gives_level_service_and_message() -> None:
    record = first_record(APACHE_22)

    assert record.fields == {
        "timestamp": "Thu Jun 09 06:07:04 2005",
        "level": "notice",
        "service": "apache",
        "message": "LDAP: Built with OpenLDAP LDAP SDK",
    }


def test_the_timestamp_and_level_are_understood() -> None:
    entry = normalize_record(first_record([APACHE_22[1]]), CONTEXT)

    assert isinstance(entry, NormalizedEntry)
    assert entry.timestamp == datetime(2005, 6, 9, 6, 7, 5, tzinfo=UTC)
    assert entry.level == "ERROR"
    assert entry.service == "apache"


def test_an_apache_24_line_has_microseconds_and_the_module_as_service() -> None:
    entry = normalize_record(first_record([APACHE_24]), CONTEXT)

    assert isinstance(entry, NormalizedEntry)
    assert entry.timestamp == datetime(2011, 9, 9, 10, 42, 29, 902022, tzinfo=UTC)
    assert entry.level == "ERROR"
    assert entry.service == "core"
    assert "File does not exist" in entry.message


def test_a_line_without_a_level_still_counts_as_a_record() -> None:
    record = first_record(["[Thu Jun 09 06:07:05 2005] something happened"])

    assert "level" not in record.fields
    assert record.fields["service"] == "apache"
    assert record.fields["message"] == "something happened"
