// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, deleteUpload, listUploads } from '../api/client'
import type { UploadListItem } from '../api/types'
import UploadHistory from './UploadHistory'

// Replace the network calls, but keep the real ApiError class.
vi.mock('../api/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/client')>()
  return { ...actual, listUploads: vi.fn(), deleteUpload: vi.fn() }
})

const listMock = vi.mocked(listUploads)
const deleteMock = vi.mocked(deleteUpload)

function makeItem(overrides: Partial<UploadListItem> = {}): UploadListItem {
  return {
    id: 1,
    filename: 'bad_deploy.jsonl',
    size_bytes: 2048,
    sha256: 'abc',
    format: 'jsonl',
    source_timezone: 'UTC',
    status: 'stored',
    created_at: '2026-12-12T10:00:00Z',
    latest_job: null,
    ...overrides,
  }
}

beforeEach(() => {
  listMock.mockReset()
  deleteMock.mockReset()
})

afterEach(cleanup)

function renderHistory(onOpen = vi.fn(), onDeleted = vi.fn()) {
  render(<UploadHistory selectedId={null} refreshKey={0} onOpen={onOpen} onDeleted={onDeleted} />)
  return { onOpen, onDeleted }
}

describe('UploadHistory', () => {
  it('shows nothing when the visitor has no uploads', async () => {
    listMock.mockResolvedValue([])
    renderHistory()

    await waitFor(() => expect(listMock).toHaveBeenCalledTimes(1))

    expect(screen.queryByRole('heading', { name: /Your uploads/ })).toBeNull()
  })

  it('lists the uploads with the state of their newest analysis', async () => {
    listMock.mockResolvedValue([
      makeItem({ id: 2, filename: 'done.log', latest_job: { id: 9, status: 'completed', finished_at: null } }),
      makeItem({ id: 1, filename: 'new.log' }),
    ])
    renderHistory()

    expect(await screen.findByText('done.log')).toBeTruthy()
    expect(screen.getByText(/Analyzed/)).toBeTruthy()
    expect(screen.getByText(/Not analyzed yet/)).toBeTruthy()
    expect(screen.getByText(/This list belongs to this browser/)).toBeTruthy()
  })

  it('opens an upload when the user clicks Open', async () => {
    const item = makeItem()
    listMock.mockResolvedValue([item])
    const { onOpen } = renderHistory()

    fireEvent.click(await screen.findByRole('button', { name: 'Open bad_deploy.jsonl' }))

    expect(onOpen).toHaveBeenCalledWith(item)
  })

  it('asks for confirmation before deleting, then deletes', async () => {
    listMock.mockResolvedValue([makeItem({ id: 4 })])
    deleteMock.mockResolvedValue(undefined)
    const { onDeleted } = renderHistory()

    fireEvent.click(await screen.findByRole('button', { name: 'Delete bad_deploy.jsonl' }))
    expect(deleteMock).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'Yes, delete' }))

    await waitFor(() => expect(onDeleted).toHaveBeenCalledWith(4))
    expect(deleteMock).toHaveBeenCalledWith(4)
  })

  it('goes back to the normal row when the user cancels', async () => {
    listMock.mockResolvedValue([makeItem()])
    renderHistory()

    fireEvent.click(await screen.findByRole('button', { name: 'Delete bad_deploy.jsonl' }))
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))

    expect(screen.queryByRole('button', { name: 'Yes, delete' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Open bad_deploy.jsonl' })).toBeTruthy()
    expect(deleteMock).not.toHaveBeenCalled()
  })

  it('puts the focus back on the Delete button when the user cancels', async () => {
    listMock.mockResolvedValue([makeItem()])
    renderHistory()

    fireEvent.click(await screen.findByRole('button', { name: 'Delete bad_deploy.jsonl' }))
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))

    expect(document.activeElement).toBe(
      screen.getByRole('button', { name: 'Delete bad_deploy.jsonl' }),
    )
  })

  it('shows the backend message when the delete is refused', async () => {
    listMock.mockResolvedValue([makeItem()])
    deleteMock.mockRejectedValue(
      new ApiError(409, 'UPLOAD_BUSY', 'This upload is still being analyzed.', null),
    )
    const { onDeleted } = renderHistory()

    fireEvent.click(await screen.findByRole('button', { name: 'Delete bad_deploy.jsonl' }))
    fireEvent.click(screen.getByRole('button', { name: 'Yes, delete' }))

    expect(await screen.findByText('This upload is still being analyzed.')).toBeTruthy()
    expect(onDeleted).not.toHaveBeenCalled()
  })
})