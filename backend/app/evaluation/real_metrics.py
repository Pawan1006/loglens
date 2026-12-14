"""Small, pure helpers for judging LogLens on real logs against an answer key.

Nothing here talks to LogLens. The evaluation script gives these functions the windows and
anomalies it read from the API, plus the answer key written by the converters.
"""

from bisect import bisect_left, bisect_right
from datetime import UTC, datetime, timedelta
from typing import Any


def parse_time(text: str) -> datetime:
    """Read an ISO time. A time without a zone is taken as UTC."""
    moment = datetime.fromisoformat(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def windows_with_alerts(
    starts: list[datetime], window_seconds: int, alert_minutes: set[str]
) -> set[datetime]:
    """The windows that overlap at least one minute in which the answer key has an alert.

    `starts` must be sorted. An alert minute is written like "2005-06-03T15:43".
    """
    width = timedelta(seconds=window_seconds)
    found: set[datetime] = set()
    for text in alert_minutes:
        minute = parse_time(text)
        # A window overlaps the minute if it starts after (minute - width) and before minute + 60 s.
        low = bisect_right(starts, minute - width)
        high = bisect_left(starts, minute + timedelta(seconds=60))
        found.update(starts[low:high])
    return found


def snap_to_window(
    starts: list[datetime], window_seconds: int, moment: datetime
) -> datetime | None:
    """The start of the window that holds `moment`, or None if no window does."""
    index = bisect_right(starts, moment) - 1
    if index >= 0 and moment < starts[index] + timedelta(seconds=window_seconds):
        return starts[index]
    return None


def score(predicted: set[Any], truth: set[Any]) -> dict[str, Any]:
    """Precision, recall and F1 of a set of flagged items against the true set.

    A value is None when it cannot be computed (nothing was flagged, or nothing was true).
    """
    hits = len(predicted & truth)
    precision = hits / len(predicted) if predicted else None
    recall = hits / len(truth) if truth else None
    if precision is None or recall is None or precision + recall == 0:
        f1 = None if precision is None or recall is None else 0.0
    else:
        f1 = 2 * precision * recall / (precision + recall)
    return {
        "flagged": len(predicted),
        "true": len(truth),
        "hits": hits,
        "precision": precision,
        "recall": recall,
        "f1": f1,
    }


def ranges_overlap(
    first_start: datetime,
    first_end: datetime,
    second_start: datetime,
    second_end: datetime,
) -> bool:
    """True if two time ranges share any moment."""
    return first_start <= second_end and second_start <= first_end
