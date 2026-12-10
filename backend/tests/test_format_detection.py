"""Tests for detecting the format of a log file."""

import json
from pathlib import Path

import pytest

from app.parsing.format_detection import (
    UnsupportedFormatError,
    detect_file_format,
    detect_format,
)


def jsonl_bytes(count: int = 3) -> bytes:
    """A small JSON Lines file with the given number of lines."""
    lines = [
        json.dumps(
            {
                "timestamp": f"2026-01-01T12:00:{i:02d}Z",
                "level": "INFO",
                "service": "api",
                "message": f"event {i}",
            }
        )
        for i in range(count)
    ]
    return ("\n".join(lines) + "\n").encode()


def test_jsonl_is_detected() -> None:
    result = detect_format(jsonl_bytes())

    assert result.format == "jsonl"
    assert result.encoding == "utf-8"
    assert result.delimiter is None


@pytest.mark.parametrize("indent", [None, 2])
def test_json_array_is_detected(indent: int | None) -> None:
    records = [{"timestamp": "2026-01-01T12:00:00Z", "message": "a"}, {"message": "b"}]
    data = json.dumps(records, indent=indent).encode()

    assert detect_format(data).format == "json"


@pytest.mark.parametrize("delimiter", [",", ";", "\t", "|"])
def test_csv_with_each_delimiter(delimiter: str) -> None:
    rows = [
        ["timestamp", "level", "service", "message"],
        ["2026-01-01 12:00:00", "INFO", "api", "started"],
        ["2026-01-01 12:00:01", "ERROR", "db", "timeout"],
    ]
    data = "\n".join(delimiter.join(row) for row in rows).encode()

    result = detect_format(data)

    assert result.format == "csv"
    assert result.delimiter == delimiter


def test_csv_with_a_quoted_comma() -> None:
    data = (
        "timestamp,level,service,message\n"
        '2026-01-01 12:00:00,INFO,api,"started, ok"\n'
        "2026-01-01 12:00:01,ERROR,db,timeout\n"
    ).encode()

    result = detect_format(data)

    assert result.format == "csv"
    assert result.delimiter == ","


@pytest.mark.parametrize(
    "text",
    [
        "2026-01-01 12:00:00,123 INFO app started\n2026-01-01 12:00:01,456 ERROR db down, retry\n",
        "[2026-01-01 12:00:00] INFO started\n[2026-01-01 12:00:01] ERROR boom\n",
        "Jan  1 12:00:00 host app[123]: started\nJan  1 12:00:01 host app[123]: failed\n",
    ],
    ids=["python-logging", "bracketed-timestamp", "syslog"],
)
def test_plain_text_styles(text: str) -> None:
    assert detect_format(text.encode()).format == "text"


def test_text_with_one_comma_per_line_is_not_csv() -> None:
    # Every line has exactly one comma, but the first line is a sentence, not column names.
    text = "Server started, listening on port 8080\n" * 3

    assert detect_format(text.encode()).format == "text"


def test_single_json_object_line_is_jsonl() -> None:
    assert detect_format(b'{"message": "hello"}\n').format == "jsonl"


def test_jsonl_with_a_few_bad_lines_is_still_jsonl() -> None:
    lines = jsonl_bytes(19).decode().splitlines()
    lines.insert(10, "this line is damaged")  # 19 good lines out of 20 = 95%
    data = ("\n".join(lines) + "\n").encode()

    assert detect_format(data).format == "jsonl"


def test_mostly_bad_json_lines_are_text() -> None:
    lines = jsonl_bytes(3).decode().splitlines()
    lines += [f"not json line {i}" for i in range(7)]  # only 3 good lines out of 10
    data = ("\n".join(lines) + "\n").encode()

    assert detect_format(data).format == "text"


def test_truncated_sample_ignores_the_cut_last_line() -> None:
    data = jsonl_bytes(5)[:-20]  # the last line is cut in half

    assert detect_format(data, truncated=True).format == "jsonl"
    # Without the flag, the cut line counts as a bad line: 4 of 5 is only 80%.
    assert detect_format(data, truncated=False).format == "text"


def test_utf8_bom_is_recognised() -> None:
    data = b"\xef\xbb\xbf" + jsonl_bytes()

    result = detect_format(data)

    assert result.format == "jsonl"
    assert result.encoding == "utf-8-sig"


def test_utf16_text_is_recognised() -> None:
    text = "2026-01-01 12:00:00 INFO started\n2026-01-01 12:00:01 ERROR failed\n"

    result = detect_format(text.encode("utf-16"))  # this adds a BOM, like PowerShell does

    assert result.format == "text"
    assert result.encoding == "utf-16"


def test_latin1_text_is_recognised() -> None:
    data = "2026-01-01 12:00:00 ERROR café failed\n".encode("latin-1") * 5

    result = detect_format(data)

    assert result.format == "text"
    assert result.encoding == "latin-1"


def test_binary_is_rejected() -> None:
    with pytest.raises(UnsupportedFormatError):
        detect_format(b"\x00\x01\x02" * 100)


@pytest.mark.parametrize("data", [b"", b"   \n\n  "])
def test_empty_or_blank_is_rejected(data: bytes) -> None:
    with pytest.raises(UnsupportedFormatError):
        detect_format(data)


def test_detect_file_format_reads_only_the_start(tmp_path: Path) -> None:
    path = tmp_path / "app.log"
    path.write_bytes(jsonl_bytes(20))  # about 1.9 KB

    # A 400-byte sample cuts the file in the middle of a line, and detection copes with it.
    assert detect_file_format(path, sample_size=400).format == "jsonl"
    assert detect_file_format(path).format == "jsonl"
