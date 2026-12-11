// A job for tests. Pass only the fields a test cares about.

import type { Job } from '../api/types'

export function makeJob(overrides: Partial<Job> = {}): Job {
  return {
    id: 1,
    status: 'queued',
    stage: null,
    progress: 0,
    error_message: null,
    ...overrides,
  } as Job
}