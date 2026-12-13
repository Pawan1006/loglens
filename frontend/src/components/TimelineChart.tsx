import { useCallback, useState } from 'react'
import type { Timeline, TimelineAnomaly } from '../api/resultTypes'
import { getTimeline } from '../api/results'
import { useLoad } from '../hooks/useLoad'
import {
  clockTime,
  columnPath,
  formatCount,
  niceTicks,
  noun,
  pluralize,
  timeAxis,
  timeToX,
} from '../lib/chart'
import { formatDateTime } from '../lib/format'
import './Timeline.css'

// The drawing area is 800 x 270 units. The SVG scales to the width of the card.
const WIDTH = 800
const HEIGHT = 270
const LEFT = 44 // room for the y-axis labels
const RIGHT = 12
const TOP = 26 // room for the incident labels
const BOTTOM = 66 // room for the anomaly strip and the x-axis labels
const PLOT_WIDTH = WIDTH - LEFT - RIGHT
const PLOT_BOTTOM = HEIGHT - BOTTOM // the baseline
const PLOT_HEIGHT = PLOT_BOTTOM - TOP
const STRIP_Y = PLOT_BOTTOM + 20 // the row of anomaly dots
const LABEL_Y = PLOT_BOTTOM + 48 // the row of time labels
const MAX_BAR_WIDTH = 24
const GAP = 2 // space between neighbouring columns
const DOT_RADIUS = 5

interface TimelineChartProps {
  jobId: number
}

// The timeline card of one finished job.
function TimelineChart({ jobId }: TimelineChartProps) {
  const load = useCallback(() => getTimeline(jobId), [jobId])
  const timeline = useLoad(load)

  return (
    <section className="card timeline">
      <h2>Timeline</h2>
      {timeline.status === 'loading' && <p className="muted">Loading the timeline…</p>}
      {timeline.status === 'error' && <p className="error">{timeline.message}</p>}
      {timeline.status === 'ready' && <TimelineView timeline={timeline.data} />}
    </section>
  )
}

interface TimelineViewProps {
  timeline: Timeline
}

// Draws the chart. It is a separate component so it can keep the hover state.
function TimelineView({ timeline }: TimelineViewProps) {
  const [hot, setHot] = useState<number | null>(null) // the window under the pointer or focus

  const axis = timeAxis(timeline.points, timeline.window_seconds)
  if (axis === null) {
    return <p>There are no time windows to draw for this job.</p>
  }

  const { points, anomalies, incidents } = timeline
  const maxErrors = points.reduce((most, point) => Math.max(most, point.error_count), 0)
  const { max, ticks } = niceTicks(maxErrors)

  const span = axis.endMs - axis.startMs
  const bandWidth = (axis.windowMs / span) * PLOT_WIDTH // the width of one window
  const barWidth = Math.max(1, Math.min(MAX_BAR_WIDTH, bandWidth - GAP))
  const yOf = (value: number) => PLOT_BOTTOM - (value / max) * PLOT_HEIGHT
  const xOf = (ms: number) => timeToX(ms, axis, LEFT, PLOT_WIDTH)

  // The anomalies of each window, found by the window's start time.
  const anomaliesAt = new Map<number, TimelineAnomaly[]>()
  for (const anomaly of anomalies) {
    const key = new Date(anomaly.window_start).getTime()
    anomaliesAt.set(key, [...(anomaliesAt.get(key) ?? []), anomaly])
  }

  // Show about eight time labels, however many windows there are.
  const labelEvery = Math.max(1, Math.ceil(points.length / 8))

  const hotPoint = hot === null ? null : points[hot]
  const hotStart = hotPoint === null ? 0 : new Date(hotPoint.window_start).getTime()
  const hotAnomalies = anomaliesAt.get(hotStart) ?? []
  const tooltipLeft = Math.min(88, Math.max(12, ((xOf(hotStart) + bandWidth / 2) / WIDTH) * 100))

  return (
    <>
      <p className="hint">
        Errors per {timeline.window_seconds ?? 60}-second window, all services together. Times are
        UTC.
      </p>
      <ul className="legend">
        <li>
          <span className="swatch swatch-errors" />
          Errors in the window
        </li>
        <li>
          <span className="swatch swatch-anomaly" />
          Window with an anomaly
        </li>
        <li>
          <span className="swatch swatch-incident" />
          Incident
        </li>
      </ul>

      <div className="chart-wrap">
        <svg
          className="chart"
          viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
          role="group"
          aria-label="Errors per time window, with incidents shaded and anomalies marked. A table view follows the chart."
        >
          {/* Gridlines and the y-axis numbers. The line at zero is the baseline. */}
          {ticks.map((tick) => (
            <g key={tick}>
              <line
                className={tick === 0 ? 'axis-line' : 'grid-line'}
                x1={LEFT}
                x2={WIDTH - RIGHT}
                y1={yOf(tick)}
                y2={yOf(tick)}
              />
              <text className="axis-text" x={LEFT - 8} y={yOf(tick) + 4} textAnchor="end">
                {tick}
              </text>
            </g>
          ))}

          {/* The incidents, shaded behind the columns. */}
          {incidents.map((incident, index) => {
            const x1 = xOf(new Date(incident.start_time).getTime())
            const x2 = xOf(new Date(incident.end_time).getTime())
            return (
              <g key={incident.id}>
                <rect
                  className="incident-band"
                  x={x1}
                  y={TOP}
                  width={Math.max(2, x2 - x1)}
                  height={PLOT_HEIGHT}
                />
                <text className="axis-text" x={x1 + 4} y={TOP - 8}>
                  Incident {index + 1}
                </text>
              </g>
            )
          })}

          {/* One column per window: the errors. */}
          {points.map((point, index) => {
            const height = (point.error_count / max) * PLOT_HEIGHT
            if (height <= 0) return null
            const x = xOf(new Date(point.window_start).getTime()) + (bandWidth - barWidth) / 2
            return (
              <path
                key={point.window_start}
                className={index === hot ? 'bar bar-hot' : 'bar'}
                d={columnPath(x, PLOT_BOTTOM, barWidth, height)}
              />
            )
          })}

          {/* A dot below the columns for every window that has an anomaly. */}
          {[...anomaliesAt.keys()].map((start) => (
            <circle
              key={start}
              className="anomaly-dot"
              cx={xOf(start) + bandWidth / 2}
              cy={STRIP_Y}
              r={DOT_RADIUS}
            />
          ))}

          {/* Time labels along the bottom. */}
          {points.map(
            (point, index) =>
              index % labelEvery === 0 && (
                <text
                  key={point.window_start}
                  className="axis-text"
                  x={xOf(new Date(point.window_start).getTime()) + bandWidth / 2}
                  y={LABEL_Y}
                  textAnchor="middle"
                >
                  {clockTime(point.window_start)}
                </text>
              ),
          )}

          {/* The hover and keyboard targets: one invisible area per window, bigger than a column. */}
          {points.map((point, index) => (
            <rect
              key={point.window_start}
              className="hit"
              x={xOf(new Date(point.window_start).getTime())}
              y={TOP}
              width={bandWidth}
              height={STRIP_Y + 14 - TOP}
              tabIndex={0}
              role="img"
              aria-label={`${clockTime(point.window_start)} UTC: ${pluralize(point.error_count, 'error')}, ${pluralize(point.warning_count, 'warning')}, ${pluralize(point.entry_count, 'log entry', 'log entries')}`}
              onPointerEnter={() => setHot(index)}
              onPointerLeave={() => setHot(null)}
              onFocus={() => setHot(index)}
              onBlur={() => setHot(null)}
            />
          ))}
        </svg>

        {hotPoint !== null && (
          <div className="chart-tooltip" style={{ left: `${tooltipLeft}%` }}>
            <p className="tooltip-time">
              {clockTime(hotPoint.window_start)} to{' '}
              {clockTime(new Date(hotStart + axis.windowMs).toISOString())} UTC
            </p>
            <p className="tooltip-row">
              <span className="key key-errors" />
              <strong>{hotPoint.error_count}</strong> {noun(hotPoint.error_count, 'error')}
            </p>
            <p className="tooltip-row">
              <strong>{hotPoint.warning_count}</strong> {noun(hotPoint.warning_count, 'warning')},{' '}
              <strong>{hotPoint.entry_count}</strong>{' '}
              {noun(hotPoint.entry_count, 'log entry', 'log entries')}
            </p>
            {hotAnomalies.map((anomaly) => (
              <p
                className="tooltip-row"
                key={`${anomaly.service}-${anomaly.metric}-${anomaly.detector}`}
              >
                <span className="key key-anomaly" />
                {anomaly.service}: {anomaly.metric.split('_').join(' ')}{' '}
                {formatCount(anomaly.observed_value)}, normal about{' '}
                {formatCount(anomaly.baseline_value)}
              </p>
            ))}
          </div>
        )}
      </div>

      {/* The same data as a table, so nothing can be read only by hovering. */}
      <details className="chart-table">
        <summary>Table view</summary>
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Window start</th>
                <th>Log entries</th>
                <th>Errors</th>
                <th>Warnings</th>
                <th>Anomalies</th>
              </tr>
            </thead>
            <tbody>
              {points.map((point) => (
                <tr key={point.window_start}>
                  <td>{formatDateTime(point.window_start)}</td>
                  <td>{point.entry_count}</td>
                  <td>{point.error_count}</td>
                  <td>{point.warning_count}</td>
                  <td>{anomaliesAt.get(new Date(point.window_start).getTime())?.length ?? 0}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {anomalies.length > 0 && (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Window start</th>
                  <th>Service</th>
                  <th>Metric</th>
                  <th>Observed</th>
                  <th>Normal about</th>
                  <th>Severity</th>
                </tr>
              </thead>
              <tbody>
                {anomalies.map((anomaly) => (
                  <tr
                    key={`${anomaly.window_start}-${anomaly.service}-${anomaly.metric}-${anomaly.detector}`}
                  >
                    <td>{formatDateTime(anomaly.window_start)}</td>
                    <td>{anomaly.service}</td>
                    <td>{anomaly.metric}</td>
                    <td>{formatCount(anomaly.observed_value)}</td>
                    <td>{formatCount(anomaly.baseline_value)}</td>
                    <td>{anomaly.severity}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </details>
    </>
  )
}

export default TimelineChart