"""Tests for the robust baseline anomaly detector."""

from datetime import UTC, datetime, timedelta

import pytest

from app.anomaly.robust_zscore import MAD_TO_SIGMA, detect_anomalies
from app.features.windows import WindowStats

START = datetime(2026, 3, 1, 10, 0, tzinfo=UTC)


def series(service: str, values: list[int], metric: str = "error_count") -> list[WindowStats]:
    """One-minute windows for a service. The chosen counter takes the given values.

    The other counters stay constant, so they never look unusual.
    """
    rows = []
    for index, value in enumerate(values):
        counts = {"entry_count": 50, "error_count": 0, "warning_count": 0, metric: value}
        rows.append(
            WindowStats(
                service=service,
                window_start=START + timedelta(minutes=index),
                window_seconds=60,
                trace_count=0,
                **counts,
            )
        )
    return rows


def test_a_steady_service_has_no_anomalies() -> None:
    assert detect_anomalies(series("api", [50] * 10, metric="entry_count")) == []


def test_an_error_spike_is_found_with_its_score() -> None:
    anomalies = detect_anomalies(series("api", [0] * 9 + [18]))

    assert len(anomalies) == 1
    spike = anomalies[0]
    assert spike.service == "api"
    assert spike.metric == "error_count"
    assert spike.window_start == START + timedelta(minutes=9)
    assert spike.value == 18
    assert spike.baseline == 0
    assert spike.score == pytest.approx(18.0)  # median 0, MAD 0, so the floor of 1 is used
    assert spike.direction == "up"


def test_a_small_burst_of_errors_is_not_flagged() -> None:
    """The quiet sample log has a window with 2 errors. That must not raise an alarm."""
    assert detect_anomalies(series("api", [0] * 9 + [2])) == []


def test_a_service_that_goes_quiet_is_flagged_as_down() -> None:
    anomalies = detect_anomalies(series("api", [60] * 9 + [5], metric="entry_count"))

    assert len(anomalies) == 1
    assert anomalies[0].metric == "entry_count"
    assert anomalies[0].value == 5
    assert anomalies[0].direction == "down"


def test_fewer_errors_than_usual_is_not_an_anomaly() -> None:
    assert detect_anomalies(series("api", [10] * 9 + [0])) == []


def test_too_few_windows_flag_nothing() -> None:
    assert detect_anomalies(series("api", [0, 0, 0, 50])) == []


def test_services_are_compared_only_with_themselves() -> None:
    windows = series("api", [0] * 9 + [18]) + series("db", [0] * 10)

    assert {anomaly.service for anomaly in detect_anomalies(windows)} == {"api"}


def test_a_longer_incident_is_still_found() -> None:
    """Three abnormal windows out of ten: the median is still the normal value."""
    anomalies = detect_anomalies(series("api", [0] * 7 + [20, 25, 30]))

    assert [anomaly.value for anomaly in anomalies] == [20, 25, 30]


def test_the_threshold_changes_the_sensitivity() -> None:
    assert detect_anomalies(series("api", [0] * 9 + [18]), threshold=20) == []
    assert len(detect_anomalies(series("api", [0] * 9 + [2]), threshold=2.0)) == 1


@pytest.mark.parametrize("threshold", [0, -1])
def test_a_threshold_of_zero_or_less_is_rejected(threshold: float) -> None:
    with pytest.raises(ValueError, match="threshold"):
        detect_anomalies(series("api", [0] * 10), threshold=threshold)


def test_results_are_sorted_by_time() -> None:
    windows = series("late", [0] * 7 + [20, 0, 0]) + series("early", [0] * 3 + [20] + [0] * 6)

    starts = [anomaly.window_start for anomaly in detect_anomalies(windows)]

    assert starts == sorted(starts)
    assert len(starts) == 2


def test_the_score_uses_the_mad_when_there_is_spread() -> None:
    """Values: sorted 10,10,10,11,11,12,12,12,13,40. Median 11.5, MAD 1.0, so scale 1.4826."""
    values = [10, 12, 11, 13, 10, 12, 11, 10, 12, 40]

    anomalies = detect_anomalies(series("api", values, metric="entry_count"))

    assert len(anomalies) == 1
    assert anomalies[0].value == 40
    assert anomalies[0].baseline == 11.5
    assert anomalies[0].score == pytest.approx(28.5 / MAD_TO_SIGMA)


def test_no_windows_means_no_anomalies() -> None:
    assert detect_anomalies([]) == []
