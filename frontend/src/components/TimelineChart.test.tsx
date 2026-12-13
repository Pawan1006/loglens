// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Timeline } from '../api/resultTypes'
import { getTimeline } from '../api/results'
import TimelineChart from './TimelineChart'

vi.mock('../api/results', () => ({ getTimeline: vi.fn() }))

afterEach(() => {
  cleanup()
  vi.resetAllMocks()
})

// Four windows. The last one has two anomalies (one per service).
const timeline = {
  job_id: 1,
  window_seconds: 60,
  points: [
    { window_start: '2026-03-01T10:03:00Z', entry_count: 249, error_count: 0, warning_count: 0 },
    { window_start: '2026-03-01T10:04:00Z', entry_count: 309, error_count: 1, warning_count: 1 },
    { window_start: '2026-03-01T10:05:00Z', entry_count: 252, error_count: 17, warning_count: 1 },
    { window_start: '2026-03-01T10:06:00Z', entry_count: 250, error_count: 20, warning_count: 1 },
  ],
  anomalies: [
    {
      service: 'api-gateway',
      metric: 'error_count',
      window_start: '2026-03-01T10:06:00Z',
      window_end: '2026-03-01T10:07:00Z',
      observed_value: 10,
      baseline_value: 0,
      score: 9.1,
      severity: 'high',
      detector: 'zscore',
    },
    {
      service: 'orders-api',
      metric: 'error_count',
      window_start: '2026-03-01T10:06:00Z',
      window_end: '2026-03-01T10:07:00Z',
      observed_value: 10,
      baseline_value: 0,
      score: 9.1,
      severity: 'high',
      detector: 'zscore',
    },
  ],
  incidents: [
    {
      id: 3,
      title: 'Anomalies in orders-api',
      severity: 'high',
      start_time: '2026-03-01T10:05:30Z',
      end_time: '2026-03-01T10:07:00Z',
    },
  ],
} as Timeline

describe('TimelineChart', () => {
  it('says so when there are no windows to draw', async () => {
    vi.mocked(getTimeline).mockResolvedValue({
      ...timeline,
      points: [],
      anomalies: [],
      incidents: [],
    })
    render(<TimelineChart jobId={1} />)

    expect(await screen.findByText('There are no time windows to draw for this job.')).toBeTruthy()
  })

  it('draws a column for each window with errors and one dot per window with an anomaly', async () => {
    vi.mocked(getTimeline).mockResolvedValue(timeline)
    const { container } = render(<TimelineChart jobId={1} />)

    await screen.findByText('Table view')
    expect(container.querySelectorAll('path.bar').length).toBe(3) // the 10:03 window has no errors
    expect(container.querySelectorAll('circle.anomaly-dot').length).toBe(1) // two anomalies, one window
  })

  it('shows the numbers and the anomalies of a window when it gets focus', async () => {
    vi.mocked(getTimeline).mockResolvedValue(timeline)
    const { container } = render(<TimelineChart jobId={1} />)

    const window = await screen.findByLabelText('10:06 UTC: 20 errors, 1 warning, 250 log entries')
    expect(container.querySelector('.chart-tooltip')).toBeNull()

    fireEvent.focus(window)
    const tooltip = container.querySelector('.chart-tooltip')
    expect(tooltip).not.toBeNull()
    expect(tooltip?.textContent).toContain('10:06 to 10:07 UTC')
    expect(tooltip?.textContent).toContain('api-gateway: error count 10, normal about 0')
    expect(tooltip?.textContent).toContain('orders-api: error count 10, normal about 0')
  })

  it('says "1 error" and "1 warning" in the singular', async () => {
    vi.mocked(getTimeline).mockResolvedValue(timeline)
    const { container } = render(<TimelineChart jobId={1} />)

    // The 10:04 window has exactly one error and one warning.
    const window = await screen.findByLabelText('10:04 UTC: 1 error, 1 warning, 309 log entries')
    fireEvent.focus(window)

    const text = container.querySelector('.chart-tooltip')?.textContent ?? ''
    expect(text).toContain('1 error')
    expect(text).not.toContain('1 errors')
    expect(text).toContain('1 warning,')
    expect(text).not.toContain('1 warnings')
  })
})