// Pure helpers for the timeline chart. No React here, so they are easy to test.

import type { TimelinePoint } from '../api/resultTypes'

const DEFAULT_WINDOW_SECONDS = 60

/** Round a maximum up to a clean axis. For example 11 gives max 15 with ticks 0, 5, 10, 15. */
export function niceTicks(maxValue: number): { max: number; ticks: number[] } {
  if (maxValue <= 0) return { max: 1, ticks: [0, 1] }
  const rawStep = maxValue / 4
  const magnitude = 10 ** Math.floor(Math.log10(rawStep))
  const candidates = [1, 2, 5, 10].map((factor) => factor * magnitude)
  // Counts are whole numbers, so a step is never smaller than 1.
  const step = Math.max(1, candidates.find((candidate) => candidate >= rawStep) ?? 10 * magnitude)
  const max = step * Math.ceil(maxValue / step)
  const ticks: number[] = []
  for (let value = 0; value <= max; value += step) ticks.push(value)
  return { max, ticks }
}

/** A column with a 4px rounded top and a square bottom, as an SVG path. */
export function columnPath(x: number, base: number, width: number, height: number): string {
  const radius = Math.min(4, width / 2, height)
  const top = base - height
  return [
    `M${x},${base}`,
    `V${top + radius}`,
    `Q${x},${top} ${x + radius},${top}`,
    `H${x + width - radius}`,
    `Q${x + width},${top} ${x + width},${top + radius}`,
    `V${base}`,
    'Z',
  ].join(' ')
}

/** The clock time of a date from the API, in UTC. For example "10:05". */
export function clockTime(iso: string): string {
  return new Date(iso).toISOString().slice(11, 16)
}

/** A count for people: whole numbers as they are, others with one decimal. */
export function formatCount(value: number): string {
  return Number.isInteger(value) ? String(value) : value.toFixed(1)
}

/** The time range the chart covers, from the first window start to the last window end. */
export interface TimeAxis {
  startMs: number
  endMs: number
  windowMs: number
}

/** The time axis of a list of windows (earliest first), or null if there are none. */
export function timeAxis(points: TimelinePoint[], windowSeconds: number | null): TimeAxis | null {
  if (points.length === 0) return null
  const windowMs = (windowSeconds ?? DEFAULT_WINDOW_SECONDS) * 1000
  const first = new Date(points[0].window_start).getTime()
  const last = new Date(points[points.length - 1].window_start).getTime()
  return { startMs: first, endMs: last + windowMs, windowMs }
}

/** The x position of a moment in time, kept inside the plot. */
export function timeToX(ms: number, axis: TimeAxis, left: number, width: number): number {
  const fraction = (ms - axis.startMs) / (axis.endMs - axis.startMs)
  return left + Math.min(1, Math.max(0, fraction)) * width
}

/** The word for a count: "error" for 1, "errors" for anything else. */
export function noun(count: number, singular: string, plural?: string): string {
  return count === 1 ? singular : (plural ?? `${singular}s`)
}

/** A count with its word. For example "1 error" or "20 errors". */
export function pluralize(count: number, singular: string, plural?: string): string {
  return `${count} ${noun(count, singular, plural)}`
}