// Addresses of the report of a job. The backend builds the report; these are plain links.

import { API_PREFIX } from './client'

export type ReportFormat = 'html' | 'md' | 'json'

/**
 * The address of the report of a job.
 * With `inline`, the browser shows the report in the tab instead of saving it as a file.
 */
export function reportUrl(jobId: number, format: ReportFormat, inline = false): string {
  const params = new URLSearchParams({ format })
  if (inline) params.set('inline', 'true')
  return `${API_PREFIX}/jobs/${jobId}/report?${params.toString()}`
}