import { describe, expect, it } from 'vitest'
import type { TimelinePoint } from '../api/resultTypes'
import {
  clockTime,
  columnPath,
  formatCount,
  niceTicks,
  noun,
  pluralize,
  timeAxis,
  timeToX,
} from './chart'

// A window with the given start time. The counts do not matter for these tests.
function point(windowStart: string): TimelinePoint {
  return { window_start: windowStart, entry_count: 10, error_count: 1, warning_count: 0 }
}

describe('niceTicks', () => {
  it('gives a small axis when there are no errors', () => {
    expect(niceTicks(0)).toEqual({ max: 1, ticks: [0, 1] })
  })

  it('rounds 20 to an axis of 0 to 20 in steps of 5', () => {
    expect(niceTicks(20)).toEqual({ max: 20, ticks: [0, 5, 10, 15, 20] })
  })

  it('rounds 11 up to 15', () => {
    expect(niceTicks(11)).toEqual({ max: 15, ticks: [0, 5, 10, 15] })
  })

  it('rounds 7 up to 8 with steps of 2', () => {
    expect(niceTicks(7)).toEqual({ max: 8, ticks: [0, 2, 4, 6, 8] })
  })

  it('uses steps of 50 for 100', () => {
    expect(niceTicks(100)).toEqual({ max: 100, ticks: [0, 50, 100] })
  })

  it('never uses a step smaller than 1, because counts are whole numbers', () => {
    expect(niceTicks(1)).toEqual({ max: 1, ticks: [0, 1] })
    expect(niceTicks(3)).toEqual({ max: 3, ticks: [0, 1, 2, 3] })
  })

  it('always starts at 0, ends at max, covers the value and has at most 5 ticks', () => {
    for (let value = 1; value <= 200; value += 1) {
      const { max, ticks } = niceTicks(value)
      expect(ticks[0]).toBe(0)
      expect(ticks[ticks.length - 1]).toBe(max)
      expect(max).toBeGreaterThanOrEqual(value)
      expect(ticks.length).toBeLessThanOrEqual(5)
    }
  })
})

describe('columnPath', () => {
  it('draws a column with a 4 pixel rounded top', () => {
    expect(columnPath(10, 100, 20, 50)).toBe(
      'M10,100 V54 Q10,50 14,50 H26 Q30,50 30,54 V100 Z',
    )
  })

  it('shrinks the rounding when the column is shorter than 4 pixels', () => {
    // Height 2, so the radius is 2 and the top is at y = 98.
    expect(columnPath(0, 100, 20, 2)).toContain('Q0,98 2,98')
  })

  it('shrinks the rounding when the column is very narrow', () => {
    // Width 2, so the radius is 1.
    expect(columnPath(0, 100, 2, 50)).toMatch(/^M0,100 V51 /)
  })
})

describe('clockTime', () => {
  it('shows hours and minutes in UTC', () => {
    expect(clockTime('2026-03-01T10:05:00Z')).toBe('10:05')
  })

  it('converts other time zones to UTC', () => {
    expect(clockTime('2026-03-01T15:35:00+05:30')).toBe('10:05')
  })
})

describe('formatCount', () => {
  it('keeps whole numbers as they are', () => {
    expect(formatCount(8)).toBe('8')
    expect(formatCount(0)).toBe('0')
  })

  it('shows other numbers with one decimal', () => {
    expect(formatCount(2.5)).toBe('2.5')
    expect(formatCount(2.46)).toBe('2.5')
  })
})

describe('timeAxis', () => {
  it('returns null when there are no windows', () => {
    expect(timeAxis([], 60)).toBeNull()
  })

  it('ends one window after the last window start', () => {
    const points = [point('2026-03-01T10:00:00Z'), point('2026-03-01T10:09:00Z')]
    expect(timeAxis(points, 60)).toEqual({
      startMs: Date.UTC(2026, 2, 1, 10, 0),
      endMs: Date.UTC(2026, 2, 1, 10, 10),
      windowMs: 60000,
    })
  })

  it('uses 60 seconds when the window size is unknown', () => {
    const axis = timeAxis([point('2026-03-01T10:00:00Z')], null)
    expect(axis?.windowMs).toBe(60000)
    expect(axis?.endMs).toBe(Date.UTC(2026, 2, 1, 10, 1))
  })
})

describe('timeToX', () => {
  const axis = { startMs: 0, endMs: 1000, windowMs: 100 }

  it('puts the middle of the axis in the middle of the plot', () => {
    expect(timeToX(500, axis, 40, 800)).toBe(440)
  })

  it('keeps moments outside the axis inside the plot', () => {
    expect(timeToX(-50, axis, 40, 800)).toBe(40)
    expect(timeToX(5000, axis, 40, 800)).toBe(840)
  })
})

describe('noun and pluralize', () => {
  it('uses the singular only for exactly 1', () => {
    expect(noun(1, 'error')).toBe('error')
    expect(noun(0, 'error')).toBe('errors')
    expect(noun(2, 'error')).toBe('errors')
  })

  it('accepts an irregular plural', () => {
    expect(noun(1, 'log entry', 'log entries')).toBe('log entry')
    expect(noun(5, 'log entry', 'log entries')).toBe('log entries')
  })

  it('puts the number in front', () => {
    expect(pluralize(1, 'warning')).toBe('1 warning')
    expect(pluralize(20, 'error')).toBe('20 errors')
    expect(pluralize(0, 'log entry', 'log entries')).toBe('0 log entries')
  })
})