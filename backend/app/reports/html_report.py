"""Render a report as one self-contained HTML page.

One file, no JavaScript, no outside files: it opens from disk and prints to PDF with the
browser's "Save as PDF".

Text that comes from log files is untrusted, so it goes through esc() everywhere. As a second
layer, the page carries a Content-Security-Policy that makes the browser refuse scripts and any
outside content, even if some text were ever left unescaped by mistake.
"""

from html import escape

from app.api.explanations import AiParagraph, ExplanationResponse
from app.api.results import IncidentDetail
from app.reports.data import ReportData, ReportIncident
from app.reports.svg_chart import render_timeline_svg
from app.reports.text import (
    LIMITATIONS,
    MAX_TABLE_ROWS,
    format_count,
    format_time,
    is_llama_model,
    plural,
    signal_label,
)

CSP = "default-src 'none'; style-src 'unsafe-inline'"

STYLE = """
:root {
  --bg: #ffffff; --text: #191919; --muted: #666666; --border: #e7e7e7; --panel: #f6f6f6;
  --series-1: #257de0; --series-2: #f47230;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #191919; --text: #efefef; --muted: #9c9c9c; --border: #303030; --panel: #222222;
    --series-1: #338ced; --series-2: #e76624;
  }
}
@media print {
  :root {
    --bg: #ffffff; --text: #000000; --muted: #555555; --border: #cccccc; --panel: #f2f2f2;
    --series-1: #257de0; --series-2: #f47230;
  }
  h2, h3 { break-after: avoid; }
  .incident, tr, svg { break-inside: avoid; }
}
body {
  margin: 0; background: var(--bg); color: var(--text);
  font: 16px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
}
main { max-width: 860px; margin: 0 auto; padding: 24px 16px 48px; }
h1 { font-size: 1.6rem; margin: 0 0 8px; }
h2 { font-size: 1.25rem; margin: 32px 0 8px; padding-top: 8px; border-top: 1px solid var(--border); }
h3 { font-size: 1.1rem; margin: 24px 0 8px; }
h4 { font-size: 1rem; margin: 16px 0 4px; }
.notice { color: var(--muted); font-size: 0.9rem; }
.label { margin: 12px 0 2px; font-weight: 600; }
code {
  font-family: ui-monospace, Consolas, monospace; font-size: 0.9em;
  background: var(--panel); padding: 1px 4px; border-radius: 3px;
}
dl.summary { display: grid; grid-template-columns: max-content 1fr; gap: 4px 16px; margin: 0; }
dl.summary dt { color: var(--muted); }
dl.summary dd { margin: 0; }
.badge {
  display: inline-block; border: 1px solid var(--muted); border-radius: 10px;
  padding: 0 8px; font-size: 0.8rem;
}
.badge-high { border-color: #dc3c3d; }
.badge-medium { border-color: #f18a59; }
ol.hypotheses > li { margin-bottom: 12px; }
ul.signals { margin: 2px 0; color: var(--muted); font-size: 0.9rem; }
.ai { border: 1px dashed var(--muted); border-radius: 6px; padding: 4px 16px; margin: 16px 0; }
table { border-collapse: collapse; width: 100%; font-size: 0.9rem; }
th, td { padding: 4px 8px; text-align: left; border-bottom: 1px solid var(--border); }
th.num, td.num { text-align: right; font-variant-numeric: tabular-nums; }
.legend { list-style: none; display: flex; flex-wrap: wrap; gap: 16px; padding: 0; margin: 0 0 8px; }
.legend li { color: var(--muted); font-size: 0.85rem; }
.swatch { display: inline-block; width: 12px; height: 12px; margin-right: 6px; vertical-align: -1px; }
.swatch-errors { background: var(--series-1); border-radius: 3px 3px 0 0; }
.swatch-anomaly { background: var(--series-2); border-radius: 50%; }
.swatch-incident { background: var(--muted); opacity: 0.25; }
.chart { display: block; width: 100%; height: auto; }
.grid-line { stroke: var(--border); stroke-width: 1; }
.axis-line { stroke: var(--muted); stroke-width: 1; opacity: 0.5; }
.axis-text { fill: var(--muted); font-size: 11px; }
.incident-band { fill: var(--muted); opacity: 0.15; }
.bar { fill: var(--series-1); }
.anomaly-dot { fill: var(--series-2); stroke: var(--bg); stroke-width: 2; }
.hit { fill: transparent; }
.hit:hover { fill: var(--muted); fill-opacity: 0.08; }
"""

# Only these severities get a colored border. Anything else gets none, and the text is always shown.
_SEVERITY_CLASSES = {"low", "medium", "high"}


def esc(text: str) -> str:
    """Escape untrusted text for HTML (also quotes, so it is safe inside attributes too)."""
    return escape(text, quote=True)


def _code_list(items: list[str]) -> str:
    return ", ".join(f"<code>{esc(item)}</code>" for item in items) or "none"


def _badge(text: str, severity: str = "") -> str:
    level = severity if severity in _SEVERITY_CLASSES else "other"
    return f'<span class="badge badge-{level}">{esc(text)}</span>'


def render_html(report: ReportData) -> str:
    """The whole report as one HTML page."""
    parts: list[str] = []
    parts += _head(f"LogLens report: {report.upload.filename}")
    parts += _header(report)
    parts += _summary(report)
    parts += _timeline(report)
    parts += _incidents(report)
    parts += _anomalies(report)
    parts += _windows(report)
    parts += _how_to_read()
    parts += ["</main>", "</body>", "</html>"]
    return "\n".join(parts) + "\n"


def _head(title: str) -> list[str]:
    return [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f'<meta http-equiv="Content-Security-Policy" content="{CSP}">',
        '<meta name="referrer" content="no-referrer">',
        f"<title>{esc(title)}</title>",
        f"<style>{STYLE}</style>",
        "</head>",
        "<body>",
        "<main>",
    ]


def _header(report: ReportData) -> list[str]:
    return [
        f"<h1>LogLens report: {esc(report.upload.filename)}</h1>",
        (
            '<p class="notice">This report lists <em>ranked hypotheses</em> found by automated '
            "analysis. They show where to look first. They are not proof of a cause.</p>"
        ),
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
    file_text = (
        f"<code>{esc(upload.filename)}</code> ({esc(upload.format or 'format unknown')}, "
        f"source time zone <code>{esc(upload.source_timezone)}</code>)"
    )
    rows = [
        ("File", file_text),
        (
            "File fingerprint (SHA-256, first 16 characters)",
            f"<code>{esc(upload.sha256[:16])}</code>",
        ),
        ("Analysis", esc(f"job {job.id}, {window}, finished {finished}")),
        ("Log covers", esc(covers)),
        ("Found", esc(f"{entries} in {windows}, {anomalies}, {incidents}")),
        ("Report made", esc(format_time(report.generated_at))),
    ]
    lines = ["<h2>Summary</h2>", '<dl class="summary">']
    lines += [f"<dt>{label}</dt><dd>{value}</dd>" for label, value in rows]
    lines.append("</dl>")
    return lines


def _timeline(report: ReportData) -> list[str]:
    return [
        "<h2>Timeline</h2>",
        (
            '<p class="notice">Errors per window, all services together. Times are UTC. '
            "Hover over a marked window to see its numbers; the tables below hold the same data.</p>"
        ),
        '<ul class="legend">',
        '<li><span class="swatch swatch-errors"></span>Errors in the window</li>',
        '<li><span class="swatch swatch-anomaly"></span>Window with an anomaly</li>',
        '<li><span class="swatch swatch-incident"></span>Incident</li>',
        "</ul>",
        render_timeline_svg(report),
    ]


def _incidents(report: ReportData) -> list[str]:
    lines = ["<h2>Incidents</h2>"]
    if report.summary.incidents == 0:
        return [*lines, "<p>LogLens found no incidents in this log.</p>"]
    for number, item in enumerate(report.incidents, start=1):
        lines += _incident(number, item)
    if report.incidents_omitted() > 0:
        lines.append(
            f"<p>Showing the first {len(report.incidents)} of {report.summary.incidents} "
            "incidents (earliest first). The others are in the dashboard.</p>"
        )
    return lines


def _incident(number: int, item: ReportIncident) -> list[str]:
    detail = item.detail
    lines = [
        '<section class="incident">',
        f"<h3>Incident {number}: {esc(detail.title)}</h3>",
        '<dl class="summary">',
        f"<dt>Severity</dt><dd>{_badge(detail.severity, detail.severity)}</dd>",
        (
            f"<dt>Time</dt><dd>{esc(format_time(detail.start_time))} to "
            f"{esc(format_time(detail.end_time))}</dd>"
        ),
        f"<dt>Affected services</dt><dd>{_code_list(detail.affected_services)}</dd>",
        "</dl>",
    ]
    lines += _hypotheses(detail)
    lines += _explanation(item.explanation)
    if item.explanation.ai_paragraph is not None:
        lines += _ai_paragraph(item.explanation.ai_paragraph)
    lines.append("</section>")
    return lines


def _hypotheses(detail: IncidentDetail) -> list[str]:
    lines = ["<h4>Ranked hypotheses (best first)</h4>"]
    if not detail.hypotheses:
        return [*lines, "<p>The ranking produced no hypotheses for this incident.</p>"]
    lines.append('<ol class="hypotheses">')
    for hypothesis in detail.hypotheses:
        lines.append(
            f"<li><code>{esc(hypothesis.service)}</code>: {esc(hypothesis.confidence)} "
            f"confidence, score {hypothesis.score:.2f}"
        )
        lines.append(f"<div>{esc(hypothesis.description)}</div>")
        lines.append('<ul class="signals">')
        for signal in hypothesis.signals:
            lines.append(
                f"<li>{esc(signal_label(signal.signal))}: {signal.value:.2f} &times; "
                f"weight {signal.weight:.2f} = {signal.contribution:.2f}</li>"
            )
        lines += ["</ul>", "</li>"]
    lines.append("</ol>")
    return lines


def _list(title: str, items: list[str]) -> list[str]:
    if not items:
        return []
    return [
        f'<p class="label">{title}</p>',
        "<ul>",
        *[f"<li>{esc(item)}</li>" for item in items],
        "</ul>",
    ]


def _explanation(response: ExplanationResponse) -> list[str]:
    rule = response.rule_based
    lines = [
        '<h4>Explanation <span class="notice">(written by rules from the evidence, no AI)</span></h4>',
        f"<p>{esc(rule.summary)}</p>",
    ]
    if rule.reasons:
        lines += ['<p class="label">Reasons:</p>', "<ul>"]
        for reason in rule.reasons:
            cited = f" (evidence: {esc(', '.join(reason.evidence))})" if reason.evidence else ""
            lines.append(f"<li>{esc(reason.text)}{cited}</li>")
        lines.append("</ul>")
    lines += _list("Next checks:", rule.next_checks)
    lines += _list("Caveats:", rule.caveats)
    if response.facts:
        lines += ['<p class="label">Evidence facts:</p>', '<ul class="facts">']
        lines += [
            f"<li><strong>{esc(fact.id)}</strong>: {esc(fact.text)}</li>" for fact in response.facts
        ]
        lines.append("</ul>")
    return lines


def _ai_paragraph(ai: AiParagraph) -> list[str]:
    lines = [
        '<aside class="ai">',
        "<h4>AI-written paragraph (optional)</h4>",
        f"<p>{esc(ai.text)}</p>",
        f'<p class="notice">{esc(ai.notice)}</p>',
    ]
    if is_llama_model(ai.model):
        lines.append('<p class="notice">Built with Llama.</p>')
    lines.append("</aside>")
    return lines


def _anomalies(report: ReportData) -> list[str]:
    anomalies = report.timeline.anomalies
    lines = ["<h2>Anomalies</h2>"]
    if not anomalies:
        return [*lines, "<p>No anomalies were found.</p>"]
    lines += [
        "<table>",
        (
            "<tr><th>Window start</th><th>Service</th><th>Metric</th>"
            '<th class="num">Observed</th><th class="num">Normal about</th><th>Severity</th></tr>'
        ),
    ]
    for anomaly in anomalies[:MAX_TABLE_ROWS]:
        lines.append(
            f'<tr><td class="time">{esc(format_time(anomaly.window_start))}</td>'
            f"<td>{esc(anomaly.service)}</td><td>{esc(anomaly.metric)}</td>"
            f'<td class="num">{format_count(anomaly.observed_value)}</td>'
            f'<td class="num">{format_count(anomaly.baseline_value)}</td>'
            f"<td>{esc(anomaly.severity)}</td></tr>"
        )
    lines.append("</table>")
    if len(anomalies) > MAX_TABLE_ROWS:
        lines.append(f"<p>Showing the first {MAX_TABLE_ROWS} of {len(anomalies)} anomalies.</p>")
    return lines


def _windows(report: ReportData) -> list[str]:
    rows = report.windows_of_interest()
    lines = ["<h2>Windows with errors or anomalies</h2>"]
    if not rows:
        return [*lines, "<p>No window had errors or anomalies.</p>"]
    lines += [
        "<table>",
        (
            '<tr><th>Window start</th><th class="num">Log entries</th><th class="num">Errors</th>'
            '<th class="num">Warnings</th><th class="num">Anomalies</th></tr>'
        ),
    ]
    for point, anomaly_count in rows[:MAX_TABLE_ROWS]:
        lines.append(
            f'<tr><td class="time">{esc(format_time(point.window_start))}</td>'
            f'<td class="num">{point.entry_count}</td><td class="num">{point.error_count}</td>'
            f'<td class="num">{point.warning_count}</td><td class="num">{anomaly_count}</td></tr>'
        )
    lines.append("</table>")
    if len(rows) > MAX_TABLE_ROWS:
        lines.append(f"<p>Showing the first {MAX_TABLE_ROWS} of {len(rows)} windows.</p>")
    return lines


def _how_to_read() -> list[str]:
    lines = [
        "<h2>How to read this report</h2>",
        "<ul>",
        "<li>An incident groups anomalies that happened close together in time.</li>",
        (
            "<li>Hypotheses are ranked by a score. The score adds up the signals shown under each "
            "hypothesis (value &times; weight = contribution).</li>"
        ),
        "<li>Evidence ids such as E1 point to the facts listed under the explanation.</li>",
    ]
    lines += [f"<li>{esc(item)}</li>" for item in LIMITATIONS]
    lines.append("</ul>")
    return lines
