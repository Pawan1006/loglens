"""One entry point for reading any supported log file."""

from collections.abc import Iterator
from pathlib import Path

from app.parsing.format_detection import FormatDetection
from app.parsing.records import ParseProblem, RawRecord
from app.parsing.structured import read_structured
from app.parsing.text_logs import read_text_file


def read_records(path: Path, detection: FormatDetection) -> Iterator[RawRecord | ParseProblem]:
    """Read a file of any supported format, one record (or problem) at a time."""
    if detection.format == "text":
        return read_text_file(path, detection)
    return read_structured(path, detection)
