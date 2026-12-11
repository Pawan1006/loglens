"""Tests for summarizing how failures travelled between services (pure logic)."""

from datetime import UTC, datetime, timedelta

from app.correlation.traces import TraceEntry, summarize_traces

T0 = datetime(2026, 3, 1, 10, 5, tzinfo=UTC)


def entry(trace: str, service: str, second: int, order: int = 0) -> TraceEntry:
    return TraceEntry(trace, service, T0 + timedelta(seconds=second), order)


def hop_pairs(summary: dict) -> set[tuple[str, str]]:
    return {(hop["from"], hop["to"]) for hop in summary["hops"]}


def test_no_entries_give_an_empty_summary() -> None:
    assert summarize_traces([]) == {
        "traces_with_problems": 0,
        "traces_across_services": 0,
        "first_service": [],
        "hops": [],
        "truncated": False,
    }


def test_a_failure_chain_in_one_request() -> None:
    entries = [
        entry("t1", "db", 1),
        entry("t1", "inventory", 2),
        entry("t1", "api", 3),
        entry("t1", "gateway", 4),
    ]

    summary = summarize_traces(entries)

    assert summary["traces_with_problems"] == 1
    assert summary["traces_across_services"] == 1
    assert summary["first_service"] == [{"service": "db", "traces": 1}]
    assert hop_pairs(summary) == {("db", "inventory"), ("inventory", "api"), ("api", "gateway")}


def test_the_first_service_is_counted_per_trace() -> None:
    entries = [
        entry("t1", "db", 1),
        entry("t1", "api", 2),
        entry("t2", "db", 1),
        entry("t3", "inventory", 1),
        entry("t3", "api", 2),
    ]

    summary = summarize_traces(entries)

    assert summary["first_service"] == [
        {"service": "db", "traces": 2},
        {"service": "inventory", "traces": 1},
    ]


def test_repeats_and_single_service_traces_make_no_extra_hops() -> None:
    entries = [
        entry("a", "db", 1),
        entry("a", "api", 2),
        entry("a", "db", 3),  # db again: not a new service
        entry("b", "db", 1),  # a request that only failed in one service
    ]

    summary = summarize_traces(entries)

    assert summary["traces_with_problems"] == 2
    assert summary["traces_across_services"] == 1
    assert summary["hops"] == [{"from": "db", "to": "api", "traces": 1}]


def test_entries_are_ordered_by_time_and_ties_by_order() -> None:
    entries = [
        entry("t", "api", 5, order=2),
        entry("t", "db", 5, order=1),  # the same second, but earlier in the log
        entry("t", "gateway", 9, order=3),
    ]

    summary = summarize_traces(entries)

    assert summary["first_service"] == [{"service": "db", "traces": 1}]
    assert hop_pairs(summary) == {("db", "api"), ("api", "gateway")}


def test_only_the_most_common_hops_are_kept() -> None:
    entries = [
        entry("t1", "db", 1),
        entry("t1", "api", 2),
        entry("t2", "db", 1),
        entry("t2", "api", 2),
        entry("t3", "api", 1),
        entry("t3", "gateway", 2),
    ]

    summary = summarize_traces(entries, max_hops=1)

    assert summary["hops"] == [{"from": "db", "to": "api", "traces": 2}]


def test_the_truncated_flag_is_passed_on() -> None:
    assert summarize_traces([], truncated=True)["truncated"] is True
