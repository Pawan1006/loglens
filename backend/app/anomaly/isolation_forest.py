"""Anomaly detection with an Isolation Forest on normalized window features.

An Isolation Forest builds many random decision trees. A window that is separated from the
others after only a few random cuts is unusual. The average number of cuts gives the score.

Each service is first measured against its own normal (the median/MAD scores of the
baseline detector), so services with very different volumes can be judged together.
Pure functions: window statistics in, a list of unusual windows out. No database here.
"""

from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from typing import NamedTuple

import numpy as np
from sklearn.ensemble import IsolationForest

from app.anomaly.robust_zscore import MIN_WINDOWS, robust_scores
from app.features.windows import WindowStats

# The counters the forest looks at, together.
# "both": a drop is unusual too (a service going quiet). "up": only a rise is unusual.
FEATURES = (
    ("entry_count", "both"),
    ("error_count", "up"),
    ("warning_count", "up"),
)

N_TREES = 200
RANDOM_SEED = 0  # a fixed seed makes the result repeatable


class WindowAnomaly(NamedTuple):
    """One unusual window of one service, judged on all counters together."""

    service: str
    window_start: datetime
    score: float  # higher = more unusual; only windows above 0 are reported


def detect_window_anomalies(windows: Iterable[WindowStats]) -> list[WindowAnomaly]:
    """Find unusual windows. The result is sorted by time, then service."""
    by_service: dict[str, list[WindowStats]] = defaultdict(list)
    for window in windows:
        by_service[window.service].append(window)

    keys: list[tuple[str, datetime]] = []
    vectors: list[list[float]] = []
    for service, rows in sorted(by_service.items()):
        if len(rows) < MIN_WINDOWS:  # too little data to say what is normal
            continue
        rows.sort(key=lambda row: row.window_start)

        columns = []
        for counter, direction in FEATURES:
            _, scores = robust_scores([getattr(row, counter) for row in rows])
            # Fewer errors or warnings than usual is not a problem.
            columns.append(scores if direction == "both" else [max(score, 0.0) for score in scores])

        for index, row in enumerate(rows):
            keys.append((service, row.window_start))
            vectors.append([column[index] for column in columns])

    if not vectors:
        return []

    data = np.array(vectors, dtype=float)
    forest = IsolationForest(n_estimators=N_TREES, contamination="auto", random_state=RANDOM_SEED)
    forest.fit(data)
    # decision_function is negative for unusual points. We flip the sign: higher = more unusual.
    scores = -forest.decision_function(data)

    found = [
        WindowAnomaly(service=service, window_start=start, score=float(score))
        for (service, start), score in zip(keys, scores, strict=True)
        if score > 0
    ]
    found.sort(key=lambda anomaly: (anomaly.window_start, anomaly.service))
    return found
