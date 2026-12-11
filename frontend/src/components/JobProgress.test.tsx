// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { makeJob } from '../test/makeJob'
import JobProgress from './JobProgress'

afterEach(cleanup)

describe('JobProgress', () => {
  it('shows the stage, the percentage and the progress bar', () => {
    const job = makeJob({ id: 7, status: 'running', stage: 'parsing', progress: 40 })
    render(<JobProgress job={job} pollError={null} onRetry={() => {}} />)

    expect(screen.getByText(/Reading the log/)).toBeTruthy()
    expect(screen.getByText(/40%/)).toBeTruthy()
    const bar = screen.getByRole('progressbar', { name: 'Analysis progress' })
    expect(bar.getAttribute('value')).toBe('40')
  })

  it('shows the error message of a failed job', () => {
    const job = makeJob({ status: 'failed', error_message: 'Could not parse the file' })
    render(<JobProgress job={job} pollError={null} onRetry={() => {}} />)

    expect(screen.getByText('Analysis failed.')).toBeTruthy()
    expect(screen.getByText('Could not parse the file')).toBeTruthy()
  })

  it('shows a poll error with a Try again button that calls onRetry', () => {
    const onRetry = vi.fn()
    render(
      <JobProgress
        job={makeJob({ status: 'running' })}
        pollError="Lost contact with the server."
        onRetry={onRetry}
      />,
    )

    expect(screen.getByText(/Lost contact with the server\./)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(onRetry).toHaveBeenCalledTimes(1)
  })

  it('has no Try again button when there is no poll error', () => {
    render(<JobProgress job={makeJob()} pollError={null} onRetry={() => {}} />)
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull()
  })
})