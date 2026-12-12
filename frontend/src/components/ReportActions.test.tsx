// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import ReportActions from './ReportActions'

afterEach(cleanup)

describe('ReportActions', () => {
  it('opens the report in a new tab that cannot reach back into the dashboard', () => {
    render(<ReportActions jobId={4} />)

    const link = screen.getByRole('link', { name: 'View report' })
    expect(link.getAttribute('href')).toBe('/api/v1/jobs/4/report?format=html&inline=true')
    expect(link.getAttribute('target')).toBe('_blank')
    expect(link.getAttribute('rel')).toContain('noopener')
  })

  it('offers a download link for each format', () => {
    render(<ReportActions jobId={4} />)

    const expected = { 'Download HTML': 'html', 'Download Markdown': 'md', 'Download JSON': 'json' }
    for (const [name, format] of Object.entries(expected)) {
      const link = screen.getByRole('link', { name })
      expect(link.getAttribute('href')).toBe(`/api/v1/jobs/4/report?format=${format}`)
      expect(link.hasAttribute('download')).toBe(true)
    }
  })
})