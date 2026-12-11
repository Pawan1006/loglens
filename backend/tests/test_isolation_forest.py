"""Tests for the Isolation Forest detector."""

from datetime import UTC, datetime, timedelta

from app.anomaly.isolation_forest import detect_window_anomalies
from app.features.windows import WindowStats

START = datetime(2026, 3, 1, 10, 0, tzinfo=UTC)


def make_windows(service: str, counts: list[tuple[int, int, int]]) -> list[WindowStats]:
    """One-minute windows. Each tuple is (entries, errors, warnings)."""
    return [
        WindowStats(
            service=service,
            window_start=START + timedelta(minutes=index),
            window_seconds=60,
            entry_count=entries,
            error_count=errors,
            warning_count=warnings,
            trace_count=0,
        )
        for index, (entries, errors, warnings) in enumerate(counts)
    ]


def steady_with_one_outlier(outlier_index: int = 20) -> list[WindowStats]:
    """Thirty normal windows with a little variation, and one clearly abnormal window."""
    counts = [(50 + index % 3, 0, index % 2) for index in range(30)]
    counts[outlier_index] = (50, 25, 12)
    return make_windows("api", counts)


def test_no_windows_and_too_few_windows_flag_nothing() -> None:
    assert detect_window_anomalies([]) == []
    assert detect_window_anomalies(make_windows("api", [(50, 0, 0)] * 4)) == []


def test_a_clear_outlier_gets_the_highest_score() -> None:
    results = detect_window_anomalies(steady_with_one_outlier(20))

    assert results
    top = max(results, key=lambda anomaly: anomaly.score)
    assert top.service == "api"
    assert top.window_start == START + timedelta(minutes=20)


def test_every_reported_score_is_positive() -> None:
    results = detect_window_anomalies(steady_with_one_outlier())

    assert all(anomaly.score > 0 for anomaly in results)


def test_the_result_is_repeatable() -> None:
    first = detect_window_anomalies(steady_with_one_outlier())
    second = detect_window_anomalies(steady_with_one_outlier())

    assert first == second


def test_results_are_sorted_by_time() -> None:
    counts = [(50 + index % 3, 0, index % 2) for index in range(30)]
    counts[5] = (50, 25, 12)
    counts[22] = (50, 30, 15)

    results = detect_window_anomalies(make_windows("api", counts))

    starts = [anomaly.window_start for anomaly in results]
    assert starts == sorted(starts)
