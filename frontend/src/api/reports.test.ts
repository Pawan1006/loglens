import { describe, expect, it } from 'vitest'
import { reportUrl } from './reports'

describe('reportUrl', () => {
  it('builds the address that shows the report in the browser', () => {
    expect(reportUrl(4, 'html', true)).toBe('/api/v1/jobs/4/report?format=html&inline=true')
  })

  it('builds the address that downloads each format', () => {
    expect(reportUrl(4, 'html')).toBe('/api/v1/jobs/4/report?format=html')
    expect(reportUrl(4, 'md')).toBe('/api/v1/jobs/4/report?format=md')
    expect(reportUrl(12, 'json')).toBe('/api/v1/jobs/12/report?format=json')
  })
})