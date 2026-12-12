"""Tests for the report data model and the Markdown and JSON renderers.

The report is built by hand here (no database), so these tests only check how it is shown.
"""

import json
from datetime import UTC, datetime, timedelta, timezone

from app.api.explanations import AiParagraph, ExplanationResponse, FactOut, notice_for
from app.api.results import (
    AnomalyOut,
    HypothesisOut,
    IncidentDetail,
    IncidentSpan,
    SignalOut,
    Timeline,
    TimelinePoint,
)
from app.explain.schema import Explanation, Reason
from app.reports.data import JobInfo, ReportData, ReportIncident, Summary, UploadInfo
from app.reports.markdown import code, escape, render_markdown
from app.reports.text import MAX_TABLE_ROWS, format_count, format_time

# --- Building blocks for a report made by hand ---


def at(hour: int, minute: int, second: int = 0) -> datetime:
    return datetime(2026, 3, 1, hour, minute, second, tzinfo=UTC)


def make_ai(model: str = "llama3.2:3b") -> AiParagraph:
    return AiParagraph(
        text="The failures began in orders-api and spread to api-gateway.",
        model=model,
        created_at=at(12, 0),
        notice=notice_for(model),
    )


def make_incident(
    title: str = "Anomalies in api-gateway, orders-api", ai: AiParagraph | None = None
) -> ReportIncident:
    hypothesis = HypothesisOut(
        rank=1,
        service="orders-api",
        description="orders-api showed trouble first",
        score=0.88,
        confidence="high",
        signals=[
            SignalOut(
                signal="trace_first", value=0.75, weight=0.5, contribution=0.38, detail="75%"
            ),
            SignalOut(signal="earliest_onset", value=1.0, weight=0.3, contribution=0.3),
            SignalOut(signal="detector_flagged", value=1.0, weight=0.2, contribution=0.2),
        ],
    )
    detail = IncidentDetail(
        id=3,
        job_id=4,
        title=title,
        severity="high",
        start_time=at(10, 5, 6),
        end_time=at(10, 7),
        affected_services=["api-gateway", "orders-api"],
        hypotheses=[hypothesis],
        evidence={},
    )
    explanation = ExplanationResponse(
        incident_id=3,
        rule_based=Explanation(
            summary="orders-api is the most likely starting point.",
            top_service="orders-api",
            reasons=[
                Reason(text="It failed first in 75% of failing traces.", evidence=["E1", "E2"])
            ],
            next_checks=["Check the last deployment of orders-api."],
            caveats=["Only the uploaded logs were analyzed."],
        ),
        facts=[FactOut(id="E1", text="orders-api had the first problem in 3 of 4 failing traces.")],
        ai_paragraph=ai,
        last_attempt_status=None if ai is None else "ok",
    )
    return ReportIncident(detail=detail, explanation=explanation)


def default_points() -> list[TimelinePoint]:
    return [
        TimelinePoint(window_start=at(10, 3), entry_count=249, error_count=0, warning_count=0),
        TimelinePoint(window_start=at(10, 4), entry_count=309, error_count=1, warning_count=1),
        TimelinePoint(window_start=at(10, 5), entry_count=252, error_count=17, warning_count=1),
        TimelinePoint(window_start=at(10, 6), entry_count=250, error_count=20, warning_count=1),
    ]


def make_anomaly(service: str = "orders-api") -> AnomalyOut:
    return AnomalyOut(
        service=service,
        metric="error_count",
        window_start=at(10, 6),
        window_end=at(10, 7),
        observed_value=10,
        baseline_value=0,
        score=9.1,
        severity="high",
        detector="zscore",
    )


def make_report(
    incidents: list[ReportIncident] | None = None,
    total: int | None = None,
    points: list[TimelinePoint] | None = None,
    anomalies: list[AnomalyOut] | None = None,
) -> ReportData:
    incidents = [make_incident()] if incidents is None else incidents
    points = default_points() if points is None else points
    anomalies = [make_anomaly()] if anomalies is None else anomalies
    timeline = Timeline(
        job_id=4,
        window_seconds=60,
        points=points,
        anomalies=anomalies,
        incidents=[
            IncidentSpan(
                id=3, title="x", severity="high", start_time=at(10, 5, 6), end_time=at(10, 7)
            )
        ],
    )
    return ReportData(
        generated_at=at(12, 0),
        upload=UploadInfo(
            filename="bad_deploy.jsonl", format="jsonl", source_timezone="UTC", sha256="a" * 64
        ),
        job=JobInfo(id=4, window_seconds=60, created_at=at(11, 59), finished_at=at(12, 0)),
        summary=Summary(
            entries=sum(point.entry_count for point in points),
            windows=len(points),
            anomalies=len(anomalies),
            incidents=len(incidents) if total is None else total,
            first_window=points[0].window_start if points else None,
            last_window_end=points[-1].window_start + timedelta(minutes=1) if points else None,
        ),
        timeline=timeline,
        incidents=incidents,
    )


# --- The Markdown report ---


def test_has_the_main_sections() -> None:
    md = render_markdown(make_report())

    assert "# LogLens report: bad_deploy.jsonl" in md
    assert "## Summary" in md
    assert "job 4, 60-second windows" in md
    assert "1060 log entries in 4 windows, 1 anomaly, 1 incident" in md
    assert "## Incidents" in md
    assert "### Incident 1: Anomalies in api-gateway, orders-api" in md
    assert "## Anomalies" in md
    assert "## Windows with errors or anomalies" in md
    assert "## How to read this report" in md
    assert md.endswith("\n")


def test_shows_ranked_hypotheses_with_their_signals() -> None:
    md = render_markdown(make_report())

    assert "1. `orders-api`: high confidence, score 0.88" in md
    assert "   - First to fail in the failing traces: 0.75 x weight 0.50 = 0.38" in md
    assert "   - Earliest to show trouble: 1.00 x weight 0.30 = 0.30" in md
    assert "   - Flagged by the anomaly detector: 1.00 x weight 0.20 = 0.20" in md


def test_shows_the_rule_based_explanation_with_evidence_ids() -> None:
    md = render_markdown(make_report())

    assert "orders-api is the most likely starting point." in md
    assert "- It failed first in 75% of failing traces. (evidence: E1, E2)" in md
    assert "- Check the last deployment of orders-api." in md
    assert "- Only the uploaded logs were analyzed." in md
    assert "- **E1:** orders-api had the first problem in 3 of 4 failing traces." in md


def test_shows_the_ai_paragraph_with_its_notice() -> None:
    md = render_markdown(make_report(incidents=[make_incident(ai=make_ai())]))

    assert "**AI-written paragraph (optional)**" in md
    assert "> The failures began in orders-api and spread to api-gateway." in md
    assert notice_for("llama3.2:3b") in md


def test_credits_llama_only_for_llama_models() -> None:
    llama = render_markdown(make_report(incidents=[make_incident(ai=make_ai("llama3.2:3b"))]))
    other = render_markdown(make_report(incidents=[make_incident(ai=make_ai("mistral:7b"))]))

    assert "Built with Llama." in llama
    assert "Built with Llama" not in other


def test_leaves_out_the_ai_section_when_there_is_none() -> None:
    md = render_markdown(make_report())
    # The "How to read" section mentions AI paragraphs in general, so look for the heading.
    assert "**AI-written paragraph (optional)**" not in md


def test_says_so_when_there_are_no_incidents() -> None:
    md = render_markdown(make_report(incidents=[]))

    assert "LogLens found no incidents in this log." in md
    assert "### Incident" not in md


def test_says_when_incidents_were_cut() -> None:
    md = render_markdown(make_report(incidents=[make_incident()], total=3))
    assert "Showing the first 1 of 3 incidents (earliest first)." in md


def test_escapes_untrusted_text() -> None:
    title = "<script>alert(1)</script> **bold** [x](http://evil.test)"
    report = make_report(incidents=[make_incident(title=title)], anomalies=[make_anomaly("a|b")])
    report.upload.filename = "bad`name.log"
    md = render_markdown(report)

    assert "<script>" not in md
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in md
    assert "\\*\\*bold\\*\\*" in md
    assert "\\[x\\](http://evil.test)" in md  # brackets escaped, so no link is made
    assert "a\\|b" in md  # a pipe would otherwise break the table
    assert "# LogLens report: bad\\`name.log" in md


def test_window_table_lists_only_windows_with_errors_or_anomalies_and_is_capped() -> None:
    md = render_markdown(make_report())
    assert "| 2026-03-01 10:03:00 UTC" not in md  # no errors and no anomaly
    assert "| 2026-03-01 10:05:00 UTC | 252 | 17 | 1 | 0 |" in md
    assert "| 2026-03-01 10:06:00 UTC | 250 | 20 | 1 | 1 |" in md

    many = [
        TimelinePoint(
            window_start=at(10, 0) + timedelta(minutes=index),
            entry_count=10,
            error_count=1,
            warning_count=0,
        )
        for index in range(100)
    ]
    capped = render_markdown(make_report(points=many, anomalies=[]))
    rows = [line for line in capped.splitlines() if line.startswith("| 2026-03-01 ")]
    assert len(rows) == MAX_TABLE_ROWS
    assert "Showing the first 60 of 100 windows." in capped


# --- The JSON report ---


def test_json_report_has_the_same_content() -> None:
    data = json.loads(make_report().to_json())

    assert data["upload"]["filename"] == "bad_deploy.jsonl"
    assert data["summary"]["entries"] == 249 + 309 + 252 + 250
    assert data["incidents"][0]["detail"]["title"] == "Anomalies in api-gateway, orders-api"
    assert data["generated_at"].startswith("2026-03-01T12:00:00")


# --- Helpers ---


def test_escape_makes_one_line_and_escapes_markdown() -> None:
    assert escape("a\n  b") == "a b"
    assert escape("<b>&") == "&lt;b&gt;&amp;"
    assert escape("*x* [y]") == "\\*x\\* \\[y\\]"


def test_code_span_handles_backticks() -> None:
    assert code("orders-api") == "`orders-api`"
    assert code("a`b") == "``a`b``"
    assert code("`x") == "`` `x ``"
    assert code("  ") == "(empty)"


def test_format_time_is_utc() -> None:
    assert format_time(datetime(2026, 3, 1, 10, 5, 6)) == "2026-03-01 10:05:06 UTC"
    india = timezone(timedelta(hours=5, minutes=30))
    assert format_time(datetime(2026, 3, 1, 15, 35, 6, tzinfo=india)) == "2026-03-01 10:05:06 UTC"


def test_format_count() -> None:
    assert format_count(8.0) == "8"
    assert format_count(0) == "0"
    assert format_count(2.5) == "2.5"
