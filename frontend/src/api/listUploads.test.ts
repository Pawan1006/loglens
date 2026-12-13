import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, listUploads } from './client'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('listUploads', () => {
  it('asks for the uploads and returns them', async () => {
    const item = { id: 3, filename: 'a.log', latest_job: null }
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify([item]), { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)

    const result = await listUploads()

    expect(fetchMock).toHaveBeenCalledWith('/api/v1/uploads', undefined)
    expect(result).toEqual([item])
  })

  it('throws an ApiError when the server refuses', async () => {
    const body = { error: { code: 'INTERNAL_ERROR', message: 'Boom', details: {}, request_id: 'r' } }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status: 500 })))

    await expect(listUploads()).rejects.toBeInstanceOf(ApiError)
  })
})