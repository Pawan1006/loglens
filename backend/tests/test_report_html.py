"""Tests for the HTML report and its inline SVG chart.

The report is built by hand with the helpers of test_report_markdown.py (no database).
"""

from datetime import timedelta

from test_report_markdown import at, make_ai, make_anomaly, make_incident, make_report

from app.api.explanations import notice_for
from app.api.results import TimelinePoint
from app.reports.html_report import render_html
from app.reports.svg_chart import column_path, nice_ticks
from app.reports.text import MAX_TABLE_ROWS


def test_is_a_complete_self_contained_page() -> None:
    html = render_html(make_report())

    assert html.startswith("<!DOCTYPE html>")
    assert '<html lang="en">' in html
    assert "<title>LogLens report: bad_deploy.jsonl</title>" in html
    assert "default-src 'none'" in html  # the browser refuses scripts and outside content
    # Nothing is loaded from outside, and there is no script at all.
    assert "<script" not in html.lower()
    assert "<link" not in html
    assert "<img" not in html
    assert "src=" not in html
    assert "href=" not in html


def test_has_the_main_sections() -> None:
    html = render_html(make_report())

    for heading in (
        "<h2>Summary</h2>",
        "<h2>Timeline</h2>",
        "<h2>Incidents</h2>",
        "<h2>Anomalies</h2>",
        "<h2>Windows with errors or anomalies</h2>",
        "<h2>How to read this report</h2>",
        "<h3>Incident 1: Anomalies in api-gateway, orders-api</h3>",
    ):
        assert heading in html
    assert "1060 log entries in 4 windows, 1 anomaly, 1 incident" in html


def test_shows_hypotheses_signals_and_the_explanation() -> None:
    html = render_html(make_report())

    assert "<code>orders-api</code>: high confidence, score 0.88" in html
    assert "First to fail in the failing traces: 0.75 &times; weight 0.50 = 0.38" in html
    assert "orders-api is the most likely starting point." in html
    assert "It failed first in 75% of failing traces. (evidence: E1, E2)" in html
    assert "Check the last deployment of orders-api." in html
    assert "Only the uploaded logs were analyzed." in html
    assert "<strong>E1</strong>: orders-api had the first problem in 3 of 4 failing traces." in html


def test_shows_the_ai_paragraph_only_when_there_is_one() -> None:
    with_llama = render_html(make_report(incidents=[make_incident(ai=make_ai("llama3.2:3b"))]))
    with_other = render_html(make_report(incidents=[make_incident(ai=make_ai("mistral:7b"))]))
    without = render_html(make_report())

    assert "AI-written paragraph (optional)" in with_llama
    assert "The failures began in orders-api and spread to api-gateway." in with_llama
    assert notice_for("llama3.2:3b") in with_llama
    assert "Built with Llama." in with_llama
    assert "Built with Llama" not in with_other
    assert 'class="ai"' not in without


def test_escapes_untrusted_text() -> None:
    title = '<script>alert(1)</script> "><img src=x onerror=alert(1)>'
    report = make_report(
        incidents=[make_incident(title=title)], anomalies=[make_anomaly("<b>x</b>")]
    )
    report.upload.filename = "</title><script>alert(2)</script>"
    html = render_html(report)

    assert "<script" not in html.lower()
    assert "<img" not in html
    assert "<b>x</b>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "&quot;&gt;&lt;img src=x onerror=alert(1)&gt;" in html
    assert "&lt;/title&gt;&lt;script&gt;alert(2)&lt;/script&gt;" in html


def test_chart_draws_columns_incident_band_and_anomaly_dots() -> None:
    html = render_html(make_report())

    assert html.count('class="bar"') == 3  # the 10:03 window has no errors
    assert html.count('class="incident-band"') == 1
    assert html.count('class="anomaly-dot"') == 1  # two anomalies in one window
    assert ">Incident 1</text>" in html
    assert ">20</text>" in html  # the top of the y-axis
    # The tooltip of the busiest window, with its anomaly.
    assert "10:06 to 10:07 UTC: 20 errors, 1 warning, 250 log entries" in html
    assert "orders-api: error count 10, normal about 0" in html


def test_chart_says_so_when_there_are_no_windows() -> None:
    html = render_html(make_report(points=[], anomalies=[]))

    assert "There are no time windows to draw for this job." in html
    assert "<svg" not in html


def test_says_so_when_there_are_no_incidents() -> None:
    html = render_html(make_report(incidents=[]))

    assert "LogLens found no incidents in this log." in html
    assert 'class="incident"' not in html


def test_says_when_incidents_were_cut() -> None:
    html = render_html(make_report(incidents=[make_incident()], total=3))
    assert "Showing the first 1 of 3 incidents (earliest first)." in html


def test_tables_show_the_numbers_and_are_capped() -> None:
    html = render_html(make_report())
    assert '<td class="num">17</td>' in html
    assert '<td class="num">252</td>' in html

    many = [
        TimelinePoint(
            window_start=at(10, 0) + timedelta(minutes=index),
            entry_count=10,
            error_count=1,
            warning_count=0,
        )
        for index in range(100)
    ]
    capped = render_html(make_report(points=many, anomalies=[]))
    assert capped.count('<td class="time">2026-03-01 ') == MAX_TABLE_ROWS
    assert "Showing the first 60 of 100 windows." in capped


def test_the_same_report_gives_the_same_page() -> None:
    assert render_html(make_report()) == render_html(make_report())


def test_nice_ticks_match_the_frontend_function() -> None:
    assert nice_ticks(0) == (1, [0, 1])
    assert nice_ticks(1) == (1, [0, 1])
    assert nice_ticks(3) == (3, [0, 1, 2, 3])
    assert nice_ticks(7) == (8, [0, 2, 4, 6, 8])
    assert nice_ticks(11) == (15, [0, 5, 10, 15])
    assert nice_ticks(20) == (20, [0, 5, 10, 15, 20])
    assert nice_ticks(100) == (100, [0, 50, 100])


def test_column_path_rounds_the_top() -> None:
    assert column_path(10, 100, 20, 50) == "M10,100 V54 Q10,50 14,50 H26 Q30,50 30,54 V100 Z"
    # A column shorter than 4 pixels gets a smaller rounding.
    assert "Q0,98 2,98" in column_path(0, 100, 20, 2)
