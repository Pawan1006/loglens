// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { getHealth, getInfo, listUploads } from './api/client'
import App from './App'

// Replace the network calls, but keep the real ApiError class.
vi.mock('./api/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./api/client')>()
  return { ...actual, getHealth: vi.fn(), listUploads: vi.fn(), getInfo: vi.fn() }
})

beforeEach(() => {
  vi.mocked(getHealth).mockResolvedValue({ status: 'ok' })
  vi.mocked(listUploads).mockResolvedValue([])
  vi.mocked(getInfo).mockResolvedValue({
    max_upload_size_mb: 100,
    max_uploads_per_visitor: 20,
    max_active_jobs_per_visitor: 2,
    session_days: 30,
    ai_model: 'llama3.2:3b',
  })
})

afterEach(() => {
  cleanup()
  vi.resetAllMocks()
})

describe('App help button', () => {
  it('opens the guide in place of the home screen and goes back', async () => {
    render(<App />)
    expect(screen.getByRole('heading', { name: /Find out what broke/ })).toBeTruthy()
    expect(screen.queryByRole('heading', { name: 'How to use LogLens' })).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'Help' }))

    expect(await screen.findByRole('heading', { name: 'How to use LogLens' })).toBeTruthy()
    expect(screen.queryByRole('heading', { name: /Find out what broke/ })).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'Back to LogLens' }))

    expect(screen.getByRole('heading', { name: /Find out what broke/ })).toBeTruthy()
    expect(screen.queryByRole('heading', { name: 'How to use LogLens' })).toBeNull()
  })
})