// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, deleteUpload } from '../api/client'
import type { Upload } from '../api/types'
import UploadSummary from './UploadSummary'

// Replace the network call, but keep the real ApiError class.
vi.mock('../api/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/client')>()
  return { ...actual, deleteUpload: vi.fn() }
})

const deleteMock = vi.mocked(deleteUpload)

const upload: Upload = {
  id: 4,
  filename: 'bad_deploy.jsonl',
  size_bytes: 1024,
  sha256: 'abc',
  format: 'jsonl',
  source_timezone: 'UTC',
  status: 'stored',
  created_at: '2026-12-12T10:00:00Z',
}

beforeEach(() => {
  deleteMock.mockReset()
})

afterEach(cleanup)

// Click "Delete this upload", then "Delete permanently".
function confirmDelete() {
  fireEvent.click(screen.getByRole('button', { name: 'Delete this upload' }))
  fireEvent.click(screen.getByRole('button', { name: 'Delete permanently' }))
}

describe('UploadSummary', () => {
  it('shows the file and a delete button, without a confirmation at first', () => {
    render(<UploadSummary upload={upload} alreadyExisted={false} onDeleted={vi.fn()} />)

    expect(screen.getByText('Upload saved')).toBeTruthy()
    expect(screen.getByText(/bad_deploy\.jsonl/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Delete this upload' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Delete permanently' })).toBeNull()
  })

  it('asks for confirmation first and deletes nothing yet', () => {
    render(<UploadSummary upload={upload} alreadyExisted={false} onDeleted={vi.fn()} />)

    fireEvent.click(screen.getByRole('button', { name: 'Delete this upload' }))

    expect(screen.getByRole('button', { name: 'Delete permanently' })).toBeTruthy()
    expect(deleteMock).not.toHaveBeenCalled()
  })

  it('goes back to the normal card when the user cancels', () => {
    render(<UploadSummary upload={upload} alreadyExisted={false} onDeleted={vi.fn()} />)

    fireEvent.click(screen.getByRole('button', { name: 'Delete this upload' }))
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))

    expect(screen.queryByRole('button', { name: 'Delete permanently' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Delete this upload' })).toBeTruthy()
    expect(deleteMock).not.toHaveBeenCalled()
  })

  it('deletes the upload after confirmation and tells the page', async () => {
    deleteMock.mockResolvedValue(undefined)
    const onDeleted = vi.fn()
    render(<UploadSummary upload={upload} alreadyExisted={false} onDeleted={onDeleted} />)

    confirmDelete()

    await waitFor(() => expect(onDeleted).toHaveBeenCalledTimes(1))
    expect(deleteMock).toHaveBeenCalledWith(4)
  })

  it('shows the backend message when the delete is refused, and keeps the upload', async () => {
    deleteMock.mockRejectedValue(
      new ApiError(409, 'UPLOAD_BUSY', 'This upload is still being analyzed.', null),
    )
    const onDeleted = vi.fn()
    render(<UploadSummary upload={upload} alreadyExisted={false} onDeleted={onDeleted} />)

    confirmDelete()

    expect(await screen.findByText('This upload is still being analyzed.')).toBeTruthy()
    expect(onDeleted).not.toHaveBeenCalled()
    // The confirmation is still there, so the user can try again or cancel.
    expect(screen.getByRole('button', { name: 'Delete permanently' })).toBeTruthy()
  })

  it('treats an upload that is already gone as deleted', async () => {
    deleteMock.mockRejectedValue(new ApiError(404, 'UPLOAD_NOT_FOUND', 'No upload.', null))
    const onDeleted = vi.fn()
    render(<UploadSummary upload={upload} alreadyExisted={true} onDeleted={onDeleted} />)

    confirmDelete()

    await waitFor(() => expect(onDeleted).toHaveBeenCalledTimes(1))
  })
})