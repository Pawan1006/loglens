// Calls to the results endpoints. They use the shared request helper from client.ts.

import { request } from './client'
import type { IncidentFull, IncidentSummary, Timeline } from './resultTypes'

/** The incidents found in a job, earliest first. */
export function getIncidents(jobId: number): Promise<IncidentSummary[]> {
  return request<IncidentSummary[]>(`/jobs/${jobId}/incidents`)
}

/** One incident with its ranked hypotheses. */
export function getIncident(incidentId: number): Promise<IncidentFull> {
  return request<IncidentFull>(`/incidents/${incidentId}`)
}

/** The data for the timeline chart of a job. */
export function getTimeline(jobId: number): Promise<Timeline> {
  return request<Timeline>(`/jobs/${jobId}/timeline`)
}