import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { deleteUpload } from './client'

const fetchMock = vi.fn()

beforeEach(() => {
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
  fetchMock.mockReset()
})

describe('deleteUpload', () => {
  it('sends DELETE to the upload and accepts the empty 204 answer', async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }))

    await expect(deleteUpload(5)).resolves.toBeUndefined()

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/v1/uploads/5')
    expect(init.method).toBe('DELETE')
  })

  it('turns a refusal from the backend into an ApiError with its code and message', async () => {
    const body = {
      error: {
        code: 'UPLOAD_BUSY',
        message: 'This upload is still being analyzed.',
        details: {},
        request_id: 'req-1',
      },
    }
    fetchMock.mockResolvedValue(
      new Response(JSON.stringify(body), {
        status: 409,
        headers: { 'Content-Type': 'application/json' },
      }),
    )

    const failure = await deleteUpload(5).catch((caught: unknown) => caught)

    expect(failure).toMatchObject({
      status: 409,
      code: 'UPLOAD_BUSY',
      message: 'This upload is still being analyzed.',
    })
  })
})