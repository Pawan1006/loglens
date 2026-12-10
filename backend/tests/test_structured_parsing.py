"""Tests for reading JSON Lines, JSON array and CSV files."""

import io
import json
from pathlib import Path

import pytest

from app.parsing.format_detection import FormatDetection, detect_file_format
from app.parsing.records import ParseProblem, RawRecord
from app.parsing.structured import read_csv, read_json_array, read_jsonl, read_structured


def only_records(items: list[RawRecord | ParseProblem]) -> list[RawRecord]:
    return [item for item in items if isinstance(item, RawRecord)]


def only_problems(items: list[RawRecord | ParseProblem]) -> list[ParseProblem]:
    return [item for item in items if isinstance(item, ParseProblem)]


# --- JSON Lines ---


def test_jsonl_records_keep_their_line_numbers() -> None:
    text = '{"a": 1}\n{"a": 2}\n{"a": 3}\n'

    records = only_records(list(read_jsonl(io.StringIO(text))))

    assert [r.line_number for r in records] == [1, 2, 3]
    assert [r.fields for r in records] == [{"a": 1}, {"a": 2}, {"a": 3}]


def test_jsonl_blank_lines_are_skipped_but_counted() -> None:
    text = '{"a": 1}\n\n{"a": 2}\n'

    records = only_records(list(read_jsonl(io.StringIO(text))))

    assert [r.line_number for r in records] == [1, 3]


def test_jsonl_bad_lines_become_problems() -> None:
    text = 'not json\n[1, 2]\n{"a": 1}\n'

    items = list(read_jsonl(io.StringIO(text)))

    assert len(items) == 3
    assert isinstance(items[0], ParseProblem)
    assert items[0].line_number == 1
    assert items[0].raw_sample == "not json"
    assert isinstance(items[1], ParseProblem)
    assert "not a JSON object" in items[1].reason
    assert isinstance(items[2], RawRecord)
    assert items[2].line_number == 3


def test_jsonl_problem_sample_is_cut() -> None:
    items = list(read_jsonl(io.StringIO("x" * 1000 + "\n")))

    problems = only_problems(items)

    assert len(problems) == 1
    assert len(problems[0].raw_sample) == 500


# --- JSON array ---


def test_json_array_pretty_printed() -> None:
    expected = [{"id": i, "message": f"m{i}"} for i in range(5)]
    text = json.dumps(expected, indent=2)

    records = only_records(list(read_json_array(io.StringIO(text))))

    assert [r.fields for r in records] == expected
    assert [r.line_number for r in records] == [1, 2, 3, 4, 5]


def test_json_array_with_tiny_chunks() -> None:
    # Braces, brackets, commas and quotes inside strings must not confuse the reader,
    # and elements are cut by the 7-character chunks in many different places.
    expected = [
        {"message": 'tricky, "quoted" ] } { text', "n": i, "ok": True, "x": None} for i in range(30)
    ]
    text = json.dumps(expected)

    items = list(read_json_array(io.StringIO(text), chunk_size=7))

    assert [r.fields for r in only_records(items)] == expected
    assert only_problems(items) == []


@pytest.mark.parametrize("text", ["[]", " [ \n ] "])
def test_json_array_empty(text: str) -> None:
    assert list(read_json_array(io.StringIO(text))) == []


def test_json_array_non_object_element_is_a_problem() -> None:
    items = list(read_json_array(io.StringIO('[{"a": 1}, 5, {"b": 2}]')))

    assert len(items) == 3
    assert isinstance(items[0], RawRecord)
    assert isinstance(items[1], ParseProblem)
    assert items[1].line_number == 2
    assert "not a JSON object" in items[1].reason
    assert isinstance(items[2], RawRecord)
    assert items[2].line_number == 3


def test_json_array_not_closed() -> None:
    items = list(read_json_array(io.StringIO('[{"a": 1}, {"b": 2}')))

    assert len(only_records(items)) == 2
    problems = only_problems(items)
    assert len(problems) == 1
    assert "not closed" in problems[0].reason


def test_json_array_broken_element_stops_reading() -> None:
    items = list(read_json_array(io.StringIO('[{"a": 1}, {"b": }, {"c": 3}]')))

    # The first element is fine. At the broken one we stop: we cannot know where the next starts.
    assert len(only_records(items)) == 1
    problems = only_problems(items)
    assert len(problems) == 1
    assert problems[0].line_number == 2


def test_json_array_wrong_start() -> None:
    items = list(read_json_array(io.StringIO('{"a": 1}')))

    assert len(items) == 1
    assert isinstance(items[0], ParseProblem)
    assert "[" in items[0].reason


def test_json_array_trailing_comma() -> None:
    items = list(read_json_array(io.StringIO('[{"a": 1},]')))

    assert len(items) == 2
    assert isinstance(items[0], RawRecord)
    assert isinstance(items[1], ParseProblem)


# --- CSV ---


def test_csv_records_use_the_header_names() -> None:
    text = "timestamp,level\n2026-01-01 12:00:00,INFO\n2026-01-01 12:00:01,ERROR\n"

    records = only_records(list(read_csv(io.StringIO(text))))

    assert [r.fields for r in records] == [
        {"timestamp": "2026-01-01 12:00:00", "level": "INFO"},
        {"timestamp": "2026-01-01 12:00:01", "level": "ERROR"},
    ]
    assert [r.line_number for r in records] == [2, 3]  # the header is line 1


def test_csv_quoted_field_with_a_line_break() -> None:
    text = 'a,b\n1,"line one\nline two"\n2,x\n'

    records = only_records(list(read_csv(io.StringIO(text))))

    assert records[0].fields == {"a": "1", "b": "line one\nline two"}
    assert records[0].line_number == 2  # the row starts on line 2 and ends on line 3
    assert records[1].line_number == 4


def test_csv_row_with_the_wrong_number_of_fields_is_a_problem() -> None:
    text = "a,b,c\n1,2,3\n4,5\n6,7,8\n"

    items = list(read_csv(io.StringIO(text)))

    assert len(items) == 3
    assert isinstance(items[0], RawRecord)
    assert isinstance(items[1], ParseProblem)
    assert items[1].line_number == 3
    assert "Expected 3 fields" in items[1].reason
    assert items[1].raw_sample == "4,5"
    assert isinstance(items[2], RawRecord)
    assert items[2].line_number == 4


def test_csv_blank_lines_are_skipped() -> None:
    records = only_records(list(read_csv(io.StringIO("a,b\n\n1,2\n"))))

    assert len(records) == 1
    assert records[0].line_number == 3


def test_csv_with_another_delimiter() -> None:
    records = only_records(list(read_csv(io.StringIO("a;b\n1;2\n"), delimiter=";")))

    assert records[0].fields == {"a": "1", "b": "2"}


# --- Reading real files (detection + reading together) ---


def test_read_a_jsonl_file(tmp_path: Path) -> None:
    path = tmp_path / "app.log"
    path.write_text('{"a": 1}\n{"a": 2}\n', encoding="utf-8")

    items = list(read_structured(path, detect_file_format(path)))

    assert [r.fields for r in only_records(items)] == [{"a": 1}, {"a": 2}]


def test_read_a_csv_file_with_a_bom(tmp_path: Path) -> None:
    path = tmp_path / "app.csv"
    path.write_bytes(b"\xef\xbb\xbf" + b"timestamp,level\n2026-01-01 12:00:00,INFO\n")

    records = only_records(list(read_structured(path, detect_file_format(path))))

    # The BOM must not stick to the first column name.
    assert list(records[0].fields) == ["timestamp", "level"]


def test_read_a_utf16_jsonl_file(tmp_path: Path) -> None:
    path = tmp_path / "app.log"
    path.write_bytes('{"a": 1}\n{"a": 2}\n'.encode("utf-16"))  # like PowerShell writes it

    records = only_records(list(read_structured(path, detect_file_format(path))))

    assert [r.fields for r in records] == [{"a": 1}, {"a": 2}]


def test_read_a_json_array_file(tmp_path: Path) -> None:
    path = tmp_path / "app.json"
    path.write_bytes(json.dumps([{"a": 1}, {"a": 2}], indent=2).encode())

    records = only_records(list(read_structured(path, detect_file_format(path))))

    assert [r.fields for r in records] == [{"a": 1}, {"a": 2}]


def test_plain_text_is_not_handled_here(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="not a structured format"):
        read_structured(tmp_path / "x.log", FormatDetection("text", "utf-8"))
