// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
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

function clickButton(name: string) {
  fireEvent.click(screen.getByRole('button', { name }))
}

describe('AnalyzePanel', () => {
  it('shows the error and lets the user try again when starting fails', async () => {
    startAnalysisMock.mockRejectedValue(
      new ApiError(404, 'UPLOAD_NOT_FOUND', 'Upload 1 not found', null),
    )
    render(<AnalyzePanel upload={upload} />)

    clickButton('Analyze this upload')
    await wait(0)

    expect(screen.getByText('Upload 1 not found')).toBeTruthy()
    const button = screen.getByRole('button', { name: 'Analyze this upload' }) as HTMLButtonElement
    expect(button.disabled).toBe(false)
  })

  it('polls until the job is complete and then shows the results', async () => {
    startAnalysisMock.mockResolvedValue(makeJob({ status: 'queued' }))
    getJobMock
      .mockResolvedValueOnce(makeJob({ status: 'running', stage: 'parsing', progress: 30 }))
      .mockResolvedValueOnce(makeJob({ status: 'completed', stage: 'done', progress: 100 }))
    render(<AnalyzePanel upload={upload} />)

    clickButton('Analyze this upload')
    await wait(0)
    expect(screen.getByText(/Waiting in the queue/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Analyze again' })).toBeTruthy()

    await wait(1000)
    expect(screen.getByText(/Reading the log/)).toBeTruthy()
    expect(screen.queryByText('results-view')).toBeNull()

    await wait(1000)
    expect(screen.getByText('Analysis complete.')).toBeTruthy()
    expect(screen.getByText('results-view')).toBeTruthy()
    expect(getJobMock).toHaveBeenCalledTimes(2)
    expect(getJobMock).toHaveBeenCalledWith(1)
  })

  it('stops polling when an update fails, and goes on after Try again', async () => {
    startAnalysisMock.mockResolvedValue(makeJob({ status: 'queued' }))
    getJobMock
      .mockRejectedValueOnce(
        new ApiError(0, 'NETWORK_ERROR', 'Could not reach the LogLens server. Is the backend running?', null),
      )
      .mockResolvedValueOnce(makeJob({ status: 'completed', stage: 'done', progress: 100 }))
    render(<AnalyzePanel upload={upload} />)

    clickButton('Analyze this upload')
    await wait(0)
    await wait(1000)
    expect(screen.getByText(/Could not reach the LogLens server/)).toBeTruthy()

    // Polling has stopped: five more seconds do not ask the server again.
    await wait(5000)
    expect(getJobMock).toHaveBeenCalledTimes(1)

    clickButton('Try again')
    await wait(1000)
    expect(screen.getByText('Analysis complete.')).toBeTruthy()
    expect(getJobMock).toHaveBeenCalledTimes(2)
  })

  it('shows why a job failed and does not poll a finished job', async () => {
    startAnalysisMock.mockResolvedValue(
      makeJob({
        status: 'failed',
        stage: 'parsing',
        progress: 40,
        error_message: 'Could not parse the file',
      }),
    )
    render(<AnalyzePanel upload={upload} />)

    clickButton('Analyze this upload')
    await wait(0)

    expect(screen.getByText('Analysis failed.')).toBeTruthy()
    expect(screen.getByText('Could not parse the file')).toBeTruthy()

    await wait(5000)
    expect(getJobMock).not.toHaveBeenCalled()
    expect(screen.queryByText('results-view')).toBeNull()
  })
})