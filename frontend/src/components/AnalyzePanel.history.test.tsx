// @vitest-environment jsdom
import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, getJob, startAnalysis } from '../api/client'
import type { Upload } from '../api/types'
import { makeJob } from '../test/makeJob'
import AnalyzePanel from './AnalyzePanel'

// Replace only the two functions that use the network. ApiError stays the real one.
vi.mock('../api/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/client')>()
  return { ...actual, startAnalysis: vi.fn(), getJob: vi.fn() }
})

// The results screen has its own tests. Here it is only a piece of text we can look for.
vi.mock('./ResultsView', () => ({ default: () => 'results-view' }))

const startAnalysisMock = vi.mocked(startAnalysis)
const getJobMock = vi.mocked(getJob)
const upload = { id: 1 } as Upload

beforeEach(() => {
  vi.useFakeTimers()
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.resetAllMocks()
})

// Move the fake clock forward and let the promises finish.
async function wait(milliseconds: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(milliseconds)
  })
}

describe('AnalyzePanel opened from the history', () => {
  it('shows the results of an earlier finished analysis without starting a new one', async () => {
    getJobMock.mockResolvedValue(makeJob({ id: 7, status: 'completed', progress: 100 }))
    render(<AnalyzePanel upload={upload} initialJobId={7} />)

    await wait(0)

    expect(getJobMock).toHaveBeenCalledWith(7)
    expect(screen.getByText('Analysis complete.')).toBeTruthy()
    expect(screen.getByText('results-view')).toBeTruthy()
    expect(startAnalysisMock).not.toHaveBeenCalled()
  })

  it('keeps following an earlier analysis that is still running', async () => {
    getJobMock
      .mockResolvedValueOnce(makeJob({ id: 7, status: 'running', stage: 'parsing', progress: 30 }))
      .mockResolvedValueOnce(makeJob({ id: 7, status: 'completed', progress: 100 }))
    render(<AnalyzePanel upload={upload} initialJobId={7} />)

    await wait(0)
    expect(screen.getByText(/Reading the log/)).toBeTruthy()

    await wait(1000)
    expect(screen.getByText('results-view')).toBeTruthy()
  })

  it('shows why the earlier analysis could not be loaded and keeps the Analyze button', async () => {
    getJobMock.mockRejectedValue(new ApiError(404, 'JOB_NOT_FOUND', 'No job with this id.', null))
    render(<AnalyzePanel upload={upload} initialJobId={7} />)

    await wait(0)

    expect(screen.getByText('No job with this id.')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Analyze this upload' })).toBeTruthy()
  })

  it('tells the page when the status of the job changes', async () => {
    getJobMock.mockResolvedValue(makeJob({ id: 7, status: 'completed', progress: 100 }))
    const onStatusChange = vi.fn()
    render(<AnalyzePanel upload={upload} initialJobId={7} onStatusChange={onStatusChange} />)

    await wait(0)

    expect(onStatusChange).toHaveBeenCalled()
  })
})