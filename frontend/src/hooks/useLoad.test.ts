// @vitest-environment jsdom
import { cleanup, renderHook, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../api/client'
import { useLoad } from './useLoad'

afterEach(cleanup)

describe('useLoad', () => {
  it('starts loading and then has the data', async () => {
    const load = vi.fn<() => Promise<string>>().mockResolvedValue('hello')
    const { result } = renderHook(() => useLoad(load))

    expect(result.current).toEqual({ status: 'loading' })
    await waitFor(() => expect(result.current.status).toBe('ready'))
    expect(result.current).toEqual({ status: 'ready', data: 'hello' })
  })

  it('shows the message of an ApiError', async () => {
    const load = vi
      .fn<() => Promise<string>>()
      .mockRejectedValue(new ApiError(404, 'NOT_FOUND', 'Not found here', null))
    const { result } = renderHook(() => useLoad(load))

    await waitFor(() => expect(result.current.status).toBe('error'))
    expect(result.current).toEqual({ status: 'error', message: 'Not found here' })
  })

  it('shows a generic message for any other error', async () => {
    const load = vi.fn<() => Promise<string>>().mockRejectedValue(new Error('boom'))
    const { result } = renderHook(() => useLoad(load))

    await waitFor(() => expect(result.current.status).toBe('error'))
    expect(result.current).toEqual({ status: 'error', message: 'Something went wrong.' })
  })

  it('loads only once when the component draws again', async () => {
    const load = vi.fn<() => Promise<string>>().mockResolvedValue('hello')
    const { result, rerender } = renderHook(() => useLoad(load))

    await waitFor(() => expect(result.current.status).toBe('ready'))
    rerender()
    expect(load).toHaveBeenCalledTimes(1)
  })
})