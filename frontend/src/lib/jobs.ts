// Helpers that describe an analysis job in words. No React here, so they are easy to test.

import type { Job, JobStatus } from '../api/types'

// The stages of the pipeline, in the order the worker runs them.
const STAGE_LABELS: Record<string, string> = {
  parsing: 'Reading the log',
  templates: 'Finding message patterns',
  clusters: 'Grouping similar errors',
  features: 'Counting entries per time window',
  anomalies: 'Looking for unusual windows',
  correlation: 'Linking anomalies into incidents',
  ranking: 'Ranking likely root causes',
}

/** A readable name for a stage. Unknown stages are shown as they are. */
export function stageLabel(stage: string | null): string {
  if (stage === null) return 'Starting'
  return STAGE_LABELS[stage] ?? stage
}

/** True once a job will not change any more. */
export function isFinished(status: JobStatus): boolean {
  return status === 'completed' || status === 'failed'
}

/** One line that says what the job is doing. */
export function describeJob(job: Job): string {
  switch (job.status) {
    case 'queued':
      return 'Waiting in the queue…'
    case 'running':
      return `${stageLabel(job.stage)}…`
    case 'completed':
      return 'Analysis complete.'
    case 'failed':
      return 'Analysis failed.'
  }
}