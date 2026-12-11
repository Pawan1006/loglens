import { describe, expect, it } from 'vitest'
import { makeJob } from '../test/makeJob'
import { describeJob, isFinished, stageLabel } from './jobs'

describe('stageLabel', () => {
  it('says Starting before the first stage is known', () => {
    expect(stageLabel(null)).toBe('Starting')
  })

  it('has a readable label for every pipeline stage', () => {
    const stages = [
      'parsing',
      'templates',
      'clusters',
      'features',
      'anomalies',
      'correlation',
      'ranking',
    ]
    for (const stage of stages) {
      expect(stageLabel(stage)).not.toBe(stage)
    }
    expect(stageLabel('parsing')).toBe('Reading the log')
  })

  it('shows an unknown stage as it is', () => {
    expect(stageLabel('done')).toBe('done')
  })
})

describe('isFinished', () => {
  it('is true for completed and failed jobs', () => {
    expect(isFinished('completed')).toBe(true)
    expect(isFinished('failed')).toBe(true)
  })

  it('is false for queued and running jobs', () => {
    expect(isFinished('queued')).toBe(false)
    expect(isFinished('running')).toBe(false)
  })
})

describe('describeJob', () => {
  it('says a queued job is waiting', () => {
    expect(describeJob(makeJob({ status: 'queued' }))).toContain('Waiting in the queue')
  })

  it('names the stage of a running job', () => {
    expect(describeJob(makeJob({ status: 'running', stage: 'ranking' }))).toContain(
      'Ranking likely root causes',
    )
  })

  it('says when the analysis is complete', () => {
    expect(describeJob(makeJob({ status: 'completed', stage: 'done' }))).toBe('Analysis complete.')
  })

  it('says when the analysis failed', () => {
    expect(describeJob(makeJob({ status: 'failed' }))).toBe('Analysis failed.')
  })
})