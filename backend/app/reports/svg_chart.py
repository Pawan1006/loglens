"""Draw the timeline of a report as an inline SVG: no JavaScript, no libraries.

It is the Python version of frontend/src/components/TimelineChart.tsx: columns for errors per
window, shaded incidents, and a row of dots under the columns for windows with an anomaly.
Hover text comes from <title> elements, which browsers show as tooltips.
"""

import math
from datetime import UTC, datetime
from html import escape

from app.api.results import AnomalyOut
from app.reports.data import ReportData
from app.reports.text import format_count, plural

# The drawing area is 800 x 270 units. The SVG scales to the width of the page.
WIDTH = 800
HEIGHT = 270
LEFT = 44  # room for the y-axis numbers
RIGHT = 12
TOP = 26  # room for the incident labels
BOTTOM = 66  # room for the anomaly row and the time labels
PLOT_WIDTH = WIDTH - LEFT - RIGHT
PLOT_BOTTOM = HEIGHT - BOTTOM  # the baseline
PLOT_HEIGHT = PLOT_BOTTOM - TOP
STRIP_Y = PLOT_BOTTOM + 20  # the row of anomaly dots
LABEL_Y = PLOT_BOTTOM + 48  # the row of time labels
MAX_BAR_WIDTH = 24
GAP = 2  # space between neighbouring columns
DOT_RADIUS = 5
DAY_SECONDS = 86400


def nice_ticks(max_value: float) -> tuple[int, list[int]]:
    """Round a maximum up to a clean axis. For example 11 gives max 15 with ticks 0, 5, 10, 15."""
    if max_value <= 0:
        return 1, [0, 1]
    raw_step = max_value / 4
    magnitude = 10 ** math.floor(math.log10(raw_step))
    candidates = [factor * magnitude for factor in (1, 2, 5, 10)]
    # Counts are whole numbers, so a step is never smaller than 1.
    step = int(max(1, next((c for c in candidates if c >= raw_step), 10 * magnitude)))
    maximum = step * math.ceil(max_value / step)
    return maximum, list(range(0, maximum + 1, step))


def _num(value: float) -> str:
    """A number for SVG: one decimal at most, no trailing zeros."""
    return f"{value + 0.0:.1f}".rstrip("0").rstrip(".")


def column_path(x: float, base: float, width: float, height: float) -> str:
    """A column with a 4px rounded top and a square bottom, as an SVG path."""
    radius = min(4.0, width / 2, height)
    top = base - height
    return " ".join(
        [
            f"M{_num(x)},{_num(base)}",
            f"V{_num(top + radius)}",
            f"Q{_num(x)},{_num(top)} {_num(x + radius)},{_num(top)}",
            f"H{_num(x + width - radius)}",
            f"Q{_num(x + width)},{_num(top)} {_num(x + width)},{_num(top + radius)}",
            f"V{_num(base)}",
            "Z",
        ]
    )


def _seconds(value: datetime) -> float:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)  # the database stores UTC
    return value.timestamp()


def _clock(seconds: float, pattern: str) -> str:
    return datetime.fromtimestamp(seconds, UTC).strftime(pattern)


def render_timeline_svg(report: ReportData) -> str:
    """The chart as an <svg> element, or a short sentence if there are no windows."""
    timeline = report.timeline
    points = timeline.points
    if not points or timeline.window_seconds is None:
        return "<p>There are no time windows to draw for this job.</p>"

    window = float(timeline.window_seconds)
    start = _seconds(points[0].window_start)
    span = _seconds(points[-1].window_start) + window - start
    band_width = window / span * PLOT_WIDTH  # the width of one window
    bar_width = max(1.0, min(float(MAX_BAR_WIDTH), band_width - GAP))
    axis_max, ticks = nice_ticks(max(point.error_count for point in points))
    pattern = "%m-%d %H:%M" if span >= DAY_SECONDS else "%H:%M"

    def x_of(seconds: float) -> float:
        fraction = (seconds - start) / span
        return LEFT + min(1.0, max(0.0, fraction)) * PLOT_WIDTH

    def y_of(value: float) -> float:
        return PLOT_BOTTOM - value / axis_max * PLOT_HEIGHT

    # The anomalies of each window, found by the window's start time.
    by_window: dict[float, list[AnomalyOut]] = {}
    for anomaly in timeline.anomalies:
        by_window.setdefault(_seconds(anomaly.window_start), []).append(anomaly)

    description = (
        f"Column chart of errors per {int(window)}-second window, all services together, "
        "with incidents shaded and windows with an anomaly marked. "
        "The tables below hold the same numbers."
    )
    parts = [
        (
            f'<svg class="chart" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" '
            'aria-labelledby="chart-title chart-desc" xmlns="http://www.w3.org/2000/svg">'
        ),
        '<title id="chart-title">Errors per time window</title>',
        f'<desc id="chart-desc">{escape(description)}</desc>',
    ]

    # Gridlines and the y-axis numbers. The line at zero is the baseline.
    for tick in ticks:
        y = y_of(tick)
        line_class = "axis-line" if tick == 0 else "grid-line"
        parts.append(
            f'<line class="{line_class}" x1="{LEFT}" x2="{WIDTH - RIGHT}" '
            f'y1="{_num(y)}" y2="{_num(y)}"/>'
        )
        parts.append(
            f'<text class="axis-text" x="{LEFT - 8}" y="{_num(y + 4)}" text-anchor="end">'
            f"{tick}</text>"
        )

    # The incidents, shaded behind the columns.
    for number, incident in enumerate(timeline.incidents, start=1):
        x1 = x_of(_seconds(incident.start_time))
        x2 = x_of(_seconds(incident.end_time))
        parts.append(
            f'<rect class="incident-band" x="{_num(x1)}" y="{TOP}" '
            f'width="{_num(max(2.0, x2 - x1))}" height="{PLOT_HEIGHT}"/>'
        )
        parts.append(
            f'<text class="axis-text" x="{_num(x1 + 4)}" y="{TOP - 8}">Incident {number}</text>'
        )

    # One column per window: the errors.
    for point in points:
        height = point.error_count / axis_max * PLOT_HEIGHT
        if height <= 0:
            continue
        x = x_of(_seconds(point.window_start)) + (band_width - bar_width) / 2
        parts.append(f'<path class="bar" d="{column_path(x, PLOT_BOTTOM, bar_width, height)}"/>')

    # A dot below the columns for every window that has an anomaly.
    for seconds in sorted(by_window):
        cx = x_of(seconds) + band_width / 2
        parts.append(
            f'<circle class="anomaly-dot" cx="{_num(cx)}" cy="{STRIP_Y}" r="{DOT_RADIUS}"/>'
        )

    # About eight time labels, however many windows there are.
    label_every = max(1, math.ceil(len(points) / 8))
    for index, point in enumerate(points):
        if index % label_every:
            continue
        x = x_of(_seconds(point.window_start)) + band_width / 2
        parts.append(
            f'<text class="axis-text" x="{_num(x)}" y="{LABEL_Y}" text-anchor="middle">'
            f"{_clock(_seconds(point.window_start), pattern)}</text>"
        )

    # Hover areas for windows with errors or anomalies. The <title> is the tooltip.
    for point in points:
        seconds = _seconds(point.window_start)
        found = by_window.get(seconds, [])
        if point.error_count == 0 and not found:
            continue
        lines = [
            (
                f"{_clock(seconds, pattern)} to {_clock(seconds + window, pattern)} UTC: "
                f"{plural(point.error_count, 'error', 'errors')}, "
                f"{plural(point.warning_count, 'warning', 'warnings')}, "
                f"{plural(point.entry_count, 'log entry', 'log entries')}"
            )
        ]
        for anomaly in found:
            metric = anomaly.metric.replace("_", " ")
            lines.append(
                f"{anomaly.service}: {metric} {format_count(anomaly.observed_value)}, "
                f"normal about {format_count(anomaly.baseline_value)}"
            )
        parts.append(
            f'<rect class="hit" x="{_num(x_of(seconds))}" y="{TOP}" width="{_num(band_width)}" '
            f'height="{STRIP_Y + 14 - TOP}"><title>{escape(chr(10).join(lines))}</title></rect>'
        )

    return "\n".join([*parts, "</svg>"])
