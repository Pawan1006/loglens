// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, getInfo } from '../api/client'
import HelpGuide from './HelpGuide'

// Replace the network call, but keep the real ApiError class.
vi.mock('../api/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/client')>()
  return { ...actual, getInfo: vi.fn() }
})

const infoMock = vi.mocked(getInfo)

beforeEach(() => {
  infoMock.mockReset()
})

afterEach(cleanup)

describe('HelpGuide', () => {
  it('shows the guide and the real limits from the server', async () => {
    infoMock.mockResolvedValue({
      max_upload_size_mb: 100,
      max_uploads_per_visitor: 20,
      max_active_jobs_per_visitor: 2,
      session_days: 30,
      ai_model: 'llama3.2:3b',
    })
    render(<HelpGuide />)

    expect(screen.getByRole('heading', { name: 'How to use LogLens' })).toBeTruthy()
    expect(await screen.findByText('Largest file: 100 MB.')).toBeTruthy()
    expect(screen.getByText('Uploads you can keep at the same time: 20.')).toBeTruthy()
    expect(screen.getByText('Analyses waiting or running at the same time: 2.')).toBeTruthy()
    expect(screen.getByText(/at least 30 days/)).toBeTruthy()
  })

  it('still shows the guide when the limits cannot be loaded', async () => {
    infoMock.mockRejectedValue(new ApiError(0, 'NETWORK_ERROR', 'Could not reach the server.', null))
    render(<HelpGuide />)

    expect(await screen.findByText('Could not reach the server.')).toBeTruthy()
    expect(screen.getByRole('heading', { name: 'Quick start' })).toBeTruthy()
    expect(screen.getByRole('heading', { name: 'Privacy' })).toBeTruthy()
  })

  it('moves the focus to the title', async () => {
    infoMock.mockResolvedValue({
      max_upload_size_mb: 100,
      max_uploads_per_visitor: 20,
      max_active_jobs_per_visitor: 2,
      session_days: 30,
      ai_model: 'llama3.2:3b',
    })
    render(<HelpGuide />)
    await screen.findByText('Largest file: 100 MB.')

    expect(document.activeElement).toBe(screen.getByRole('heading', { name: 'How to use LogLens' }))
  })
})