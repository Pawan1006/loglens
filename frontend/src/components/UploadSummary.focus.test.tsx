// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Upload } from '../api/types'
import UploadSummary from './UploadSummary'

afterEach(cleanup)

const upload = {
  id: 3,
  filename: 'bad_deploy.jsonl',
  size_bytes: 2048,
  sha256: 'abc',
  format: 'jsonl',
  source_timezone: 'UTC',
  status: 'stored',
  created_at: '2026-12-12T10:00:00Z',
} as Upload

describe('UploadSummary focus', () => {
  it('puts the focus back on "Delete this upload" when the user cancels', () => {
    render(<UploadSummary upload={upload} alreadyExisted={false} onDeleted={vi.fn()} />)

    fireEvent.click(screen.getByRole('button', { name: 'Delete this upload' }))
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))

    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Delete this upload' }))
  })
})