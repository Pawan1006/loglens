import { describe, expect, it } from 'vitest'
import { formatBytes, formatDateTime, formatScore, formatTimeRange } from './format'

describe('formatBytes', () => {
  it('shows small sizes in bytes', () => {
    expect(formatBytes(0)).toBe('0 B')
    expect(formatBytes(1023)).toBe('1023 B')
  })

  it('shows kilobytes with one decimal', () => {
    expect(formatBytes(1024)).toBe('1.0 KB')
    expect(formatBytes(1536)).toBe('1.5 KB')
    expect(formatBytes(442714)).toBe('432.3 KB')
  })

  it('shows megabytes with one decimal', () => {
    expect(formatBytes(1024 * 1024)).toBe('1.0 MB')
    expect(formatBytes(5 * 1024 * 1024)).toBe('5.0 MB')
  })
})

describe('formatDateTime', () => {
  it('shows the date and the minute in UTC', () => {
    expect(formatDateTime('2026-03-01T10:05:00Z')).toBe('2026-03-01 10:05 UTC')
  })

  it('converts other time zones to UTC', () => {
    expect(formatDateTime('2026-03-01T15:35:00+05:30')).toBe('2026-03-01 10:05 UTC')
  })
})

describe('formatTimeRange', () => {
  it('joins two dates', () => {
    expect(formatTimeRange('2026-03-01T10:05:06Z', '2026-03-01T10:07:00Z')).toBe(
      '2026-03-01 10:05 UTC to 2026-03-01 10:07 UTC',
    )
  })
})

describe('formatScore', () => {
  it('always shows two decimals', () => {
    expect(formatScore(0.9412)).toBe('0.94')
    expect(formatScore(0.5)).toBe('0.50')
    expect(formatScore(1)).toBe('1.00')
  })
})