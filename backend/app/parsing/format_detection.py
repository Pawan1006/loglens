"""Work out what kind of log file we have by looking at its content.

Everything here is a pure function. We never trust the file extension or the
Content-Type, because both are only claims made by the sender.
"""

import codecs
import csv
import json
import re
from dataclasses import dataclass
from pathlib import Path

# We only read the start of the file. It is enough to recognise the format.
SAMPLE_SIZE = 64 * 1024  # 64 KB
MAX_SAMPLE_LINES = 50

# A format is accepted when at least this share of the sampled lines fit it.
# Real logs sometimes contain a damaged line, so we do not demand 100%.
MIN_MATCH_RATIO = 0.9

# The separators we try for CSV files, in this order.
CSV_DELIMITERS = (",", ";", "\t", "|")

# A JSON array of objects starts like "[ {" (or is just "[]").
# A text log such as "[2026-01-01 12:00:00] INFO ..." does not match, so it is not mistaken for JSON.
JSON_ARRAY_START = re.compile(r"^\s*\[\s*[{\]]")

# A CSV column name: a letter or underscore first, then letters, digits, "_", "." or "-".
# No spaces. This keeps ordinary sentences and timestamps from looking like a header.
HEADER_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-]*$")


class UnsupportedFormatError(Exception):
    """The file is not text we can read (binary, or nothing readable in it)."""


@dataclass(frozen=True)
class FormatDetection:
    """What we learned about a file."""

    format: str  # "jsonl", "json", "csv" or "text"
    encoding: str  # "utf-8", "utf-8-sig", "utf-16" or "latin-1"
    delimiter: str | None = None  # only set for csv


def decode_sample(sample: bytes) -> tuple[str, str]:
    """Turn the sample bytes into text. Returns (text, encoding name)."""
    # Some tools put a few marker bytes (a "BOM") at the very start to announce the encoding.
    if sample.startswith(codecs.BOM_UTF8):
        return sample.decode("utf-8-sig", errors="replace"), "utf-8-sig"
    if sample.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return sample.decode("utf-16", errors="replace"), "utf-16"

    # NUL bytes (value 0) almost never appear in text files. They mean "binary file".
    if b"\x00" in sample:
        raise UnsupportedFormatError("The file looks binary (it contains NUL bytes).")

    text = sample.decode("utf-8", errors="replace")

    # "\ufffd" marks a byte that is not valid UTF-8. We skip the last 3 characters,
    # because a sample cut off in the middle of a character may end with one.
    broken = text[:-3].count("\ufffd")
    if broken > len(text) // 100:  # more than 1% broken: it is not really UTF-8
        # Latin-1 maps every byte to some character, so it never fails.
        return sample.decode("latin-1"), "latin-1"

    return text, "utf-8"


def sample_lines(text: str, truncated: bool) -> list[str]:
    """The non-empty lines of the sample that we will examine."""
    lines = text.splitlines()
    if truncated and len(lines) > 1:
        lines = lines[:-1]  # the sample ended mid-file, so the last line is probably cut in half
    non_empty = [line for line in lines if line.strip()]
    return non_empty[:MAX_SAMPLE_LINES]


def looks_like_jsonl(lines: list[str]) -> bool:
    """True when (nearly) every line is a JSON object."""
    if not lines:
        return False

    objects = 0
    for line in lines:
        try:
            if isinstance(json.loads(line), dict):
                objects += 1
        except ValueError:  # not valid JSON
            pass
    return objects / len(lines) >= MIN_MATCH_RATIO


def detect_csv_delimiter(lines: list[str]) -> str | None:
    """Return the separator if the lines look like a CSV table, otherwise None."""
    if len(lines) < 2:  # we need a header and at least one row
        return None

    for delimiter in CSV_DELIMITERS:
        try:
            rows = list(csv.reader(lines, delimiter=delimiter))
        except csv.Error:
            continue
        if len(rows) < 2:
            continue

        header = rows[0]
        if len(header) < 2:  # this separator did not split the header
            continue

        # The first row must look like column names, not like data.
        if not all(HEADER_NAME.match(name.strip()) for name in header):
            continue

        # Almost all rows must have the same number of fields as the header.
        data_rows = rows[1:]
        same_width = sum(1 for row in data_rows if len(row) == len(header))
        if same_width / len(data_rows) >= MIN_MATCH_RATIO:
            return delimiter

    return None


def detect_format(sample: bytes, truncated: bool = False) -> FormatDetection:
    """Decide the format from the first bytes of a file.

    truncated says the sample is only the start of a bigger file, so its last line may be cut.
    Raises UnsupportedFormatError for binary or empty files.
    """
    text, encoding = decode_sample(sample)
    if not text.strip():
        raise UnsupportedFormatError("The file has no readable text.")

    # 1. A JSON array: "[ {...}, {...} ]"
    if JSON_ARRAY_START.match(text):
        return FormatDetection("json", encoding)

    lines = sample_lines(text, truncated)

    # 2. JSON Lines: one JSON object per line
    if looks_like_jsonl(lines):
        return FormatDetection("jsonl", encoding)

    # 3. CSV: a header row of column names, then rows of the same width
    delimiter = detect_csv_delimiter(lines)
    if delimiter is not None:
        return FormatDetection("csv", encoding, delimiter)

    # 4. Anything else that is readable is plain text
    return FormatDetection("text", encoding)


def detect_file_format(path: Path, sample_size: int = SAMPLE_SIZE) -> FormatDetection:
    """Read only the start of the file at path and detect its format."""
    with path.open("rb") as handle:
        sample = handle.read(sample_size + 1)  # one extra byte tells us if the file is bigger

    truncated = len(sample) > sample_size
    return detect_format(sample[:sample_size], truncated)
