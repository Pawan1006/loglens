"""The shapes of data passed between the parsing steps."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.parsing.redaction import redact_text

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
    raw_sample: str  # the start of the offending text, redacted and cut to MAX_SAMPLE_CHARS


@dataclass(frozen=True)
class NormalizedEntry:
    """One log entry in the standard shape, whatever format it came from."""

    line_number: int
    timestamp: datetime  # always timezone-aware, always UTC
    level: str  # DEBUG, INFO, WARNING, ERROR, CRITICAL or UNKNOWN
    service: str  # "unknown" when the log has no such information
    message: str  # secrets and personal data are already removed
    trace_id: str | None = None
    extra: dict[str, Any] | None = None  # every other field, flattened and redacted


def make_problem(line_number: int, reason: str, raw_text: str) -> ParseProblem:
    """Create a ParseProblem. Secrets are removed first, then the sample is cut to fit.

    We look at a little more text than we keep, and cut only AFTER redacting. That way a
    secret can never be cut in half and left partly visible.
    """
    visible = redact_text(raw_text[: MAX_SAMPLE_CHARS * 4])
    return ParseProblem(line_number, redact_text(reason), visible[:MAX_SAMPLE_CHARS])
