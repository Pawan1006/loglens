"""The shapes of data passed between the parsing steps."""

from dataclasses import dataclass
from typing import Any

# A sample of a bad line is cut to this length (the parse_errors column holds 500 characters).
MAX_SAMPLE_CHARS = 500


@dataclass(frozen=True)
class RawRecord:
    """One record read from a file, with its fields exactly as they were."""

    line_number: int  # 1-based position in the file (the element number for a JSON array)
    fields: dict[str, Any]


@dataclass(frozen=True)
class ParseProblem:
    """Something we could not read. We keep it, so nothing disappears silently."""

    line_number: int
    reason: str  # a short explanation for a human
    raw_sample: str  # the start of the offending text, cut to MAX_SAMPLE_CHARS


def make_problem(line_number: int, reason: str, raw_text: str) -> ParseProblem:
    """Create a ParseProblem, cutting the sample so it always fits the database column."""
    return ParseProblem(line_number, reason, raw_text[:MAX_SAMPLE_CHARS])
