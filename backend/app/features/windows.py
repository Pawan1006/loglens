"""Time-window features: count what each service logged in each time window.

Pure functions: no database, no web code. The caller supplies one Observation per log entry
and gets one WindowStats per service per window. Windows with no entries are included, with
zero counts, because "this service went quiet" is exactly the kind of thing we want to detect.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import NamedTuple

DEFAULT_WINDOW_SECONDS = 60
MIN_WINDOW_SECONDS = 1
MAX_WINDOW_SECONDS = 3600

# The most rows (services x windows) we are willing to create for one upload.
MAX_WINDOW_ROWS = 500_000

ERROR_LEVELS = frozenset({"ERROR", "CRITICAL"})
WARNING_LEVELS = frozenset({"WARNING"})

# Windows are counted from this moment, so they line up with the clock.
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


class TooManyWindowsError(ValueError):
    """The result would have more rows than MAX_WINDOW_ROWS."""


class Observation(NamedTuple):
    """The few facts about a log entry that the window counts need."""

    timestamp: datetime  # timezone-aware
    service: str
    level: str
    trace_id: str | None


@dataclass(frozen=True)
class WindowStats:
    """What one service did in one window."""

    service: str
    window_start: datetime  # UTC
    window_seconds: int
    entry_count: int
    error_count: int  # ERROR and CRITICAL
    warning_count: int
    trace_count: int  # distinct trace ids


@dataclass
class Counts:
    """Numbers being collected for one (service, window) while we read the entries."""

    entries: int = 0
    errors: int = 0
    warnings: int = 0
    traces: set[str] = field(default_factory=set)


def check_window_seconds(window_seconds: int) -> None:
    """Raise ValueError unless the window size is allowed."""
    if not MIN_WINDOW_SECONDS <= window_seconds <= MAX_WINDOW_SECONDS:
        raise ValueError(
            f"window_seconds must be between {MIN_WINDOW_SECONDS} and {MAX_WINDOW_SECONDS}."
        )


def floor_to_window(timestamp: datetime, window_seconds: int) -> datetime:
    """The start of the window that contains the timestamp.

    Whole-second integer arithmetic, so there are no floating-point surprises at a boundary.
    """
    if timestamp.tzinfo is None:
        raise ValueError("The timestamp needs a timezone.")

    elapsed = timestamp - EPOCH
    whole_seconds = elapsed.days * 86_400 + elapsed.seconds  # drops the microseconds (rounds down)
    window_start = whole_seconds - whole_seconds % window_seconds
    return EPOCH + timedelta(seconds=window_start)


def build_windows(observations: Iterable[Observation], window_seconds: int) -> list[WindowStats]:
    """Count entries per service per window, including the empty windows.

    The result is sorted by service, then by time. Raises ValueError for a bad window size and
    TooManyWindowsError if the result would be too big.
    """
    check_window_seconds(window_seconds)

    # Step 1: one pass over the entries, counting into a dictionary.
    counts: dict[tuple[str, datetime], Counts] = {}
    for observation in observations:
        key = (observation.service, floor_to_window(observation.timestamp, window_seconds))
        if key not in counts:
            counts[key] = Counts()
        bucket = counts[key]

        bucket.entries += 1
        if observation.level in ERROR_LEVELS:
            bucket.errors += 1
        elif observation.level in WARNING_LEVELS:
            bucket.warnings += 1
        if observation.trace_id:
            bucket.traces.add(observation.trace_id)

    if not counts:
        return []

    # Step 2: work out how many rows we will create, and refuse if it is too many.
    services = sorted({service for service, _ in counts})
    first = min(start for _, start in counts)
    last = max(start for _, start in counts)
    step = timedelta(seconds=window_seconds)
    window_count = (last - first) // step + 1

    rows = window_count * len(services)
    if rows > MAX_WINDOW_ROWS:
        raise TooManyWindowsError(
            f"This would create {rows:,} windows. Use a larger window size or a shorter log."
        )

    # Step 3: one row per service per window. Windows without entries get zeros.
    result: list[WindowStats] = []
    for service in services:
        for index in range(window_count):
            start = first + index * step
            bucket = counts.get((service, start), Counts())
            result.append(
                WindowStats(
                    service=service,
                    window_start=start,
                    window_seconds=window_seconds,
                    entry_count=bucket.entries,
                    error_count=bucket.errors,
                    warning_count=bucket.warnings,
                    trace_count=len(bucket.traces),
                )
            )
    return result
