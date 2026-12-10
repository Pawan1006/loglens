"""Readers for the structured formats: JSON Lines, JSON array and CSV.

Each reader produces two kinds of items, one after the other:
  - RawRecord     a good record, with its fields exactly as they were in the file
  - ParseProblem  something we could not read (the reader carries on where it can)

Readers do not raise errors for bad data, because messy logs are normal.
They also never load the whole file: items are produced one at a time.
"""

import csv
import json
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import TextIO

from app.parsing.format_detection import FormatDetection
from app.parsing.records import ParseProblem, RawRecord, make_problem

STRUCTURED_FORMATS = ("jsonl", "json", "csv")

# How much text we read from the file at a time when reading a JSON array.
CHUNK_SIZE = 64 * 1024

# One element of a JSON array may not be bigger than this (in characters). It stops a broken
# element from making us read the rest of a huge file into memory.
MAX_ELEMENT_CHARS = 8 * 1024 * 1024


# ---------------------------------------------------------------------------
# JSON Lines: one JSON object per line
# ---------------------------------------------------------------------------


def read_jsonl(stream: Iterable[str]) -> Iterator[RawRecord | ParseProblem]:
    """Read JSON Lines. Blank lines are skipped (but still counted in the line numbers)."""
    for line_number, line in enumerate(stream, start=1):
        text = line.strip()
        if not text:
            continue

        try:
            value = json.loads(text)
        except ValueError:  # the line is not valid JSON
            yield make_problem(line_number, "The line is not valid JSON.", text)
            continue

        if isinstance(value, dict):
            yield RawRecord(line_number, value)
        else:
            yield make_problem(line_number, "The line is valid JSON but not a JSON object.", text)


# ---------------------------------------------------------------------------
# JSON array: [ {...}, {...}, ... ]
# ---------------------------------------------------------------------------


class TextBuffer:
    """Holds a piece of the file's text, so we can look ahead and read more when needed."""

    def __init__(self, stream: TextIO, chunk_size: int) -> None:
        self.stream = stream
        self.chunk_size = chunk_size
        self.text = ""  # the text we hold
        self.pos = 0  # how far into self.text we have already used
        self.finished = False  # True once the file has no more text

    def read_more(self) -> bool:
        """Read another chunk. Returns False when the file has no more text."""
        if self.finished:
            return False

        chunk = self.stream.read(self.chunk_size)
        if not chunk:
            self.finished = True
            return False

        # Throw away the text we already used, and add the new chunk after what is left.
        self.text = self.text[self.pos :] + chunk
        self.pos = 0
        return True

    def skip_whitespace(self) -> bool:
        """Move past spaces and line breaks. Returns False if the text ran out."""
        while True:
            while self.pos < len(self.text) and self.text[self.pos].isspace():
                self.pos += 1
            if self.pos < len(self.text):
                return True
            if not self.read_more():
                return False


def read_json_array(
    stream: TextIO, chunk_size: int = CHUNK_SIZE
) -> Iterator[RawRecord | ParseProblem]:
    """Read a JSON array of objects, one element at a time.

    If the array is damaged we cannot know where the next element starts, so we report one
    problem and stop. (Line-based formats can skip a bad line and carry on. An array cannot.)
    """
    decoder = json.JSONDecoder()
    buffer = TextBuffer(stream, chunk_size)
    element = 0  # how many elements we have read so far

    # The file must start with "[".
    if not buffer.skip_whitespace() or buffer.text[buffer.pos] != "[":
        yield make_problem(
            1,
            "The file should hold a JSON array, but it does not start with '['.",
            buffer.text[buffer.pos :],
        )
        return
    buffer.pos += 1

    expecting_value = True  # True right after "[" or ","; False right after an element
    is_first = True

    while True:
        if not buffer.skip_whitespace():
            yield make_problem(
                element + 1, "The JSON array is not closed: the file ends too early.", ""
            )
            return
        char = buffer.text[buffer.pos]

        # After an element we expect "," (another element) or "]" (the end).
        if not expecting_value:
            if char == ",":
                buffer.pos += 1
                expecting_value = True
                continue
            if char == "]":
                return
            yield make_problem(
                element + 1,
                "Expected ',' or ']' after an array element.",
                buffer.text[buffer.pos :],
            )
            return

        if char == "]" and is_first:  # an empty array: "[]"
            return

        # Decode one element. If the text we hold ends in the middle of it, read more and retry.
        while True:
            try:
                value, end = decoder.raw_decode(buffer.text, buffer.pos)
            except json.JSONDecodeError:
                held = len(buffer.text) - buffer.pos
                if held < MAX_ELEMENT_CHARS and buffer.read_more():
                    continue
                yield make_problem(
                    element + 1, "Invalid JSON in this array element.", buffer.text[buffer.pos :]
                )
                return

            # An element that ends exactly where our text ends may continue in the next
            # chunk (think of the number 12 and 3 arriving as "12" and "3"). Read more, retry.
            if end == len(buffer.text) and buffer.read_more():
                continue
            break

        element += 1
        is_first = False
        if isinstance(value, dict):
            yield RawRecord(element, value)
        else:
            yield make_problem(
                element, "This array element is not a JSON object.", buffer.text[buffer.pos : end]
            )
        buffer.pos = end
        expecting_value = False


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------


def read_csv(stream: Iterable[str], delimiter: str = ",") -> Iterator[RawRecord | ParseProblem]:
    """Read a CSV file. The first row holds the column names."""
    reader = csv.reader(stream, delimiter=delimiter)
    header: list[str] | None = None
    previous_line = 0  # the last file line used by the rows so far

    while True:
        try:
            row = next(reader)
        except StopIteration:
            return
        except csv.Error as error:  # for example a field that is far too large
            yield make_problem(reader.line_num, f"CSV error: {error}", "")
            previous_line = reader.line_num
            continue

        # A row can span several lines when a quoted field contains a line break.
        first_line = previous_line + 1
        previous_line = reader.line_num

        if not row:  # a blank line
            continue

        if header is None:
            header = [name.strip() for name in row]
            continue

        if len(row) != len(header):
            yield make_problem(
                first_line,
                f"Expected {len(header)} fields but found {len(row)}.",
                delimiter.join(row),
            )
            continue

        yield RawRecord(first_line, dict(zip(header, row, strict=True)))


# ---------------------------------------------------------------------------
# Reading a file from disk
# ---------------------------------------------------------------------------


def read_structured(path: Path, detection: FormatDetection) -> Iterator[RawRecord | ParseProblem]:
    """Read a structured file, using the result of format detection.

    Raises ValueError at once (not on the first item) if the format is not structured.
    """
    if detection.format not in STRUCTURED_FORMATS:
        raise ValueError(f"'{detection.format}' is not a structured format.")
    return _read_file(path, detection)


def _read_file(path: Path, detection: FormatDetection) -> Iterator[RawRecord | ParseProblem]:
    # The csv module wants newline="" so it can handle line breaks inside quoted fields itself.
    newline = "" if detection.format == "csv" else None

    with path.open("r", encoding=detection.encoding, errors="replace", newline=newline) as stream:
        if detection.format == "jsonl":
            yield from read_jsonl(stream)
        elif detection.format == "json":
            yield from read_json_array(stream)
        else:
            yield from read_csv(stream, detection.delimiter or ",")
