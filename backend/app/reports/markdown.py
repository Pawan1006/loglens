"""Render a report as Markdown.

Text that comes from log files (service names, titles, messages) is untrusted. It is escaped,
so a name like "<script>" or "[link](http://...)" shows up as plain text and cannot turn into
HTML or a link when the file is opened in a Markdown viewer. Text inside a code span is shown
literally by Markdown, so service names are put in code spans.
"""

import re

from app.api.explanations import AiParagraph, ExplanationResponse
from app.api.results import IncidentDetail
from app.reports.data import ReportData, ReportIncident
from app.reports.text import (
    LIMITATIONS,
    MAX_TABLE_ROWS,
    format_count,
    format_time,
    is_llama_model,
    plural,
    signal_label,
)

# Characters that Markdown or HTML would treat as markup, and what to write instead.
_ESCAPES = {
    "\\": "\\\\",
    "`": "\\`",
    "*": "\\*",
    "[": "\\[",
    "]": "\\]",
    "|": "\\|",
    "<": "&lt;",
    ">": "&gt;",
    "&": "&amp;",
}


def escape(text: str) -> str:
    """Make untrusted text safe for Markdown: one line, no markup."""
    one_line = " ".join(text.split())
    return "".join(_ESCAPES.get(char, char) for char in one_line)


def code(text: str) -> str:
    """Put text in a code span, for example `orders-api`. Handles backticks inside the text."""
    one_line = " ".join(text.split())
    if not one_line:
        return "(empty)"
    longest = max((len(run) for run in re.findall(r"`+", one_line)), default=0)
    fence = "`" * (longest + 1)
    pad = " " if one_line.startswith("`") or one_line.endswith("`") else ""
    return f"{fence}{pad}{one_line}{pad}{fence}"


def _code_list(items: list[str]) -> str:
    return ", ".join(code(item) for item in items) or "none"


def render_markdown(report: ReportData) -> str:
    """The whole report as one Markdown text."""
    lines: list[str] = []
    lines += _header(report)
    lines += _summary(report)
    lines += _incidents(report)
    lines += _anomalies(report)
    lines += _windows(report)
    lines += _how_to_read()
    return "\n".join(lines).rstrip() + "\n"


def _header(report: ReportData) -> list[str]:
    return [
        f"# LogLens report: {escape(report.upload.filename)}",
        "",
        (
            "> This report lists *ranked hypotheses* found by automated analysis. "
            "They show where to look first. They are not proof of a cause."
        ),
        "",
    ]


def _summary(report: ReportData) -> list[str]:
    upload, job, summary = report.upload, report.job, report.summary
    if job.window_seconds is None:
        window = "unknown window size"
    else:
        window = f"{job.window_seconds}-second windows"
    finished = "n/a" if job.finished_at is None else format_time(job.finished_at)
    if summary.first_window is None or summary.last_window_end is None:
        covers = "no time windows"
    else:
        covers = f"{format_time(summary.first_window)} to {format_time(summary.last_window_end)}"
    entries = plural(summary.entries, "log entry", "log entries")
    windows = plural(summary.windows, "window", "windows")
    anomalies = plural(summary.anomalies, "anomaly", "anomalies")
    incidents = plural(summary.incidents, "incident", "incidents")
    file_format = escape(upload.format or "format unknown")
    return [
        "## Summary",
        "",
        (
            f"- **File:** {code(upload.filename)} ({file_format}, "
            f"source time zone {code(upload.source_timezone)})"
        ),
        f"- **File fingerprint (SHA-256, first 16 characters):** {code(upload.sha256[:16])}",
        f"- **Analysis:** job {job.id}, {window}, finished {finished}",
        f"- **Log covers:** {covers}",
        f"- **Found:** {entries} in {windows}, {anomalies}, {incidents}",
        f"- **Report made:** {format_time(report.generated_at)}",
        "",
    ]


def _incidents(report: ReportData) -> list[str]:
    lines = ["## Incidents", ""]
    if report.summary.incidents == 0:
        return [*lines, "LogLens found no incidents in this log.", ""]
    for number, item in enumerate(report.incidents, start=1):
        lines += _incident(number, item)
    if report.incidents_omitted() > 0:
        lines += [
            (
                f"Showing the first {len(report.incidents)} of {report.summary.incidents} "
                "incidents (earliest first). The others are in the dashboard."
            ),
            "",
        ]
    return lines


def _incident(number: int, item: ReportIncident) -> list[str]:
    detail = item.detail
    lines = [
        f"### Incident {number}: {escape(detail.title)}",
        "",
        f"- **Severity:** {escape(detail.severity)}",
        f"- **Time:** {format_time(detail.start_time)} to {format_time(detail.end_time)}",
        f"- **Affected services:** {_code_list(detail.affected_services)}",
        "",
    ]
    lines += _hypotheses(detail)
    lines += _explanation(item.explanation)
    if item.explanation.ai_paragraph is not None:
        lines += _ai_paragraph(item.explanation.ai_paragraph)
    return lines


def _hypotheses(detail: IncidentDetail) -> list[str]:
    lines = ["**Ranked hypotheses** (best first)", ""]
    if not detail.hypotheses:
        return [*lines, "The ranking produced no hypotheses for this incident.", ""]
    for hypothesis in detail.hypotheses:
        lines.append(
            f"{hypothesis.rank}. {code(hypothesis.service)}: {escape(hypothesis.confidence)} "
            f"confidence, score {hypothesis.score:.2f}"
        )
        lines.append(f"   - {escape(hypothesis.description)}")
        for signal in hypothesis.signals:
            lines.append(
                f"   - {escape(signal_label(signal.signal))}: {signal.value:.2f} "
                f"x weight {signal.weight:.2f} = {signal.contribution:.2f}"
            )
    lines.append("")
    return lines


def _bullets(title: str, items: list[str]) -> list[str]:
    if not items:
        return []
    return [title, "", *[f"- {escape(item)}" for item in items], ""]


def _explanation(response: ExplanationResponse) -> list[str]:
    rule = response.rule_based
    lines = [
        "**Explanation** (written by rules from the evidence, no AI)",
        "",
        escape(rule.summary),
        "",
    ]
    if rule.reasons:
        lines += ["Reasons:", ""]
        for reason in rule.reasons:
            cited = f" (evidence: {escape(', '.join(reason.evidence))})" if reason.evidence else ""
            lines.append(f"- {escape(reason.text)}{cited}")
        lines.append("")
    lines += _bullets("Next checks:", rule.next_checks)
    lines += _bullets("Caveats:", rule.caveats)
    if response.facts:
        lines += ["Evidence facts:", ""]
        lines += [f"- **{escape(fact.id)}:** {escape(fact.text)}" for fact in response.facts]
        lines.append("")
    return lines


def _ai_paragraph(ai: AiParagraph) -> list[str]:
    lines = [
        "**AI-written paragraph (optional)**",
        "",
        f"> {escape(ai.text)}",
        ">",
        f"> {escape(ai.notice)}",
    ]
    if is_llama_model(ai.model):
        lines += [">", "> Built with Llama."]
    return [*lines, ""]


def _anomalies(report: ReportData) -> list[str]:
    anomalies = report.timeline.anomalies
    lines = ["## Anomalies", ""]
    if not anomalies:
        return [*lines, "No anomalies were found.", ""]
    lines += [
        "| Window start | Service | Metric | Observed | Normal about | Severity |",
        "|---|---|---|---:|---:|---|",
    ]
    for anomaly in anomalies[:MAX_TABLE_ROWS]:
        cells = [
            format_time(anomaly.window_start),
            escape(anomaly.service),
            escape(anomaly.metric),
            format_count(anomaly.observed_value),
            format_count(anomaly.baseline_value),
            escape(anomaly.severity),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")
    if len(anomalies) > MAX_TABLE_ROWS:
        lines += [f"Showing the first {MAX_TABLE_ROWS} of {len(anomalies)} anomalies.", ""]
    return lines


def _windows(report: ReportData) -> list[str]:
    rows = report.windows_of_interest()
    lines = ["## Windows with errors or anomalies", ""]
    if not rows:
        return [*lines, "No window had errors or anomalies.", ""]
    lines += [
        "| Window start | Log entries | Errors | Warnings | Anomalies |",
        "|---|---:|---:|---:|---:|",
    ]
    for point, anomaly_count in rows[:MAX_TABLE_ROWS]:
        lines.append(
            f"| {format_time(point.window_start)} | {point.entry_count} | {point.error_count} "
            f"| {point.warning_count} | {anomaly_count} |"
        )
    lines.append("")
    if len(rows) > MAX_TABLE_ROWS:
        lines += [f"Showing the first {MAX_TABLE_ROWS} of {len(rows)} windows.", ""]
    return lines


def _how_to_read() -> list[str]:
    lines = [
        "## How to read this report",
        "",
        "- An incident groups anomalies that happened close together in time.",
        (
            "- Hypotheses are ranked by a score. The score adds up the signals shown under each "
            "hypothesis (value x weight = contribution)."
        ),
        "- Evidence ids such as E1 point to the facts listed under the explanation.",
    ]
    lines += [f"- {item}" for item in LIMITATIONS]
    lines.append("")
    return lines
