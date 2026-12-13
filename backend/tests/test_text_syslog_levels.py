"""Syslog lines: the level is read from the message, and the modern layout with an ISO
timestamp ("host program[pid]: message") is split into host, service and process id."""

from app.parsing.records import RawRecord
from app.parsing.text_logs import parse_iso_line, parse_syslog_line, read_text


def test_classic_syslog_reads_the_level_from_the_message() -> None:
    fields = parse_syslog_line("Mar  1 11:10:05 db01 postgres[9906]: ERROR:  disk is full")
    assert fields is not None
    assert fields["host"] == "db01"
    assert fields["service"] == "postgres"
    assert fields["pid"] == "9906"
    assert fields["level"] == "ERROR"
    assert fields["message"] == "disk is full"


def test_classic_syslog_reads_a_bracketed_level() -> None:
    fields = parse_syslog_line(
        "Mar  1 11:11:00 web01 nginx[812]: [error] 812#812: upstream timed out"
    )
    assert fields is not None
    assert fields["level"].upper() == "ERROR"
    assert fields["message"] == "812#812: upstream timed out"


def test_classic_syslog_knows_the_panic_level() -> None:
    fields = parse_syslog_line("Mar  1 11:12:00 db01 postgres[1]: PANIC:  could not write")
    assert fields is not None
    assert fields["level"] == "PANIC"


def test_classic_syslog_without_a_level_has_no_level_field() -> None:
    fields = parse_syslog_line('Mar  1 10:00:00 web01 nginx[1]: 10.0.0.1 - - "GET / HTTP/1.1" 200')
    assert fields is not None
    assert "level" not in fields


def test_iso_syslog_is_split_into_host_service_pid_level_and_message() -> None:
    fields = parse_iso_line(
        "2026-03-01T10:00:00.387000+00:00 db01 postgres[9906]: ERROR:  disk is full"
    )
    assert fields is not None
    assert fields["timestamp"] == "2026-03-01T10:00:00.387000+00:00"
    assert fields["host"] == "db01"
    assert fields["service"] == "postgres"
    assert fields["pid"] == "9906"
    assert fields["level"] == "ERROR"
    assert fields["message"] == "disk is full"


def test_an_application_line_with_a_level_first_is_not_read_as_syslog() -> None:
    fields = parse_iso_line("2026-01-01 12:00:00 INFO worker[3]: started")
    assert fields is not None
    assert fields["level"] == "INFO"
    assert "host" not in fields


def test_an_ordinary_sentence_with_a_colon_is_not_read_as_syslog() -> None:
    fields = parse_iso_line("2026-01-01 12:00:00 Retry attempt: 3")
    assert fields is not None
    assert "host" not in fields
    assert "service" not in fields
    assert fields["message"] == "Retry attempt: 3"


def test_an_iso_line_without_a_process_id_keeps_the_old_behaviour() -> None:
    fields = parse_iso_line("2026-03-01T10:00:00+00:00 db01 kernel: out of memory")
    assert fields is not None
    assert "host" not in fields
    assert fields["message"] == "db01 kernel: out of memory"


def test_a_modern_syslog_file_is_read_with_services_and_levels() -> None:
    lines = [f"2026-03-01T10:00:0{n}+00:00 web01 nginx[80{n}]: request {n} done" for n in range(6)]
    lines.append("2026-03-01T10:00:07+00:00 db01 postgres[9]: ERROR:  disk is full")

    records = list(read_text(lines))

    assert len(records) == 7
    assert all(isinstance(record, RawRecord) for record in records)
    last = records[-1]
    assert isinstance(last, RawRecord)
    assert last.fields["service"] == "postgres"
    assert last.fields["level"] == "ERROR"
