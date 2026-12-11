"""Anomaly detection with a robust baseline (median and MAD).

Pure functions: window statistics in, a list of anomalies out. No database here.
"""

import statistics
from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from typing import NamedTuple

from app.features.windows import WindowStats

# A window is flagged when its score reaches this value (the usual cut-off for this score).
DEFAULT_THRESHOLD = 3.5
# Fewer windows than this for a service: the median and MAD mean nothing, so flag nothing.
MIN_WINDOWS = 5
# Turns the MAD into something comparable with a standard deviation.
MAD_TO_SIGMA = 1.4826
# The scale never falls below this many entries, nor below this share of the median.
# Without a floor, a series of zeros (MAD = 0) would divide by zero.
MIN_SCALE = 1.0
RELATIVE_SCALE_FLOOR = 0.1

# (counter name, which direction counts as unusual)
# "up": only unusually high values. "both": high and low (a service going quiet).
METRICS = (
    ("error_count", "up"),
    ("warning_count", "up"),
    ("entry_count", "both"),
)


class Anomaly(NamedTuple):
    """One unusual window of one service."""

    service: str
    window_start: datetime
    metric: str  # which counter: error_count, warning_count or entry_count
    value: int  # what was counted in this window
    baseline: float  # the typical value (median) of this service
    score: float  # how many "spreads" away from typical; the sign shows the direction
    direction: str  # "up" or "down"


def robust_scores(values: list[int]) -> tuple[float, list[float]]:
    """Return (median, one score per value)."""
    center = statistics.median(values)
    mad = statistics.median(abs(value - center) for value in values)
    floor = max(MIN_SCALE, RELATIVE_SCALE_FLOOR * abs(center))
    scale = max(MAD_TO_SIGMA * mad, floor)
    return float(center), [(value - center) / scale for value in values]


def detect_anomalies(
    windows: Iterable[WindowStats], threshold: float = DEFAULT_THRESHOLD
) -> list[Anomaly]:
    """Find unusual windows. Each service is compared only with itself.

    The result is sorted by time, then service, then counter.
    """
    if threshold <= 0:
        raise ValueError("threshold must be greater than 0.")

    by_service: dict[str, list[WindowStats]] = defaultdict(list)
    for window in windows:
        by_service[window.service].append(window)

    found: list[Anomaly] = []
    for service, rows in by_service.items():
        if len(rows) < MIN_WINDOWS:
            continue
        rows.sort(key=lambda row: row.window_start)

        for metric, direction in METRICS:
            values = [getattr(row, metric) for row in rows]
            center, scores = robust_scores(values)
            for row, value, score in zip(rows, values, scores, strict=True):
                unusual = score >= threshold if direction == "up" else abs(score) >= threshold
                if unusual:
                    found.append(
                        Anomaly(
                            service=service,
                            window_start=row.window_start,
                            metric=metric,
                            value=value,
                            baseline=center,
                            score=score,
                            direction="up" if score > 0 else "down",
                        )
                    )

    found.sort(key=lambda anomaly: (anomaly.window_start, anomaly.service, anomaly.metric))
    return found
