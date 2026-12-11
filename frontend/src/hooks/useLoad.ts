// A small hook that loads data once and reports where it stands.

import { useEffect, useState } from 'react'
import { ApiError } from '../api/client'

export type LoadState<T> =
  | { status: 'loading' }
  | { status: 'ready'; data: T }
  | { status: 'error'; message: string }

/**
 * Run `load` when the component appears and report loading, ready or error.
 *
 * IMPORTANT: `load` must keep the same identity between renders, so create it with
 * useCallback. If it changed on every render, this would fetch again and again.
 * To start over for a different id, give the component a new `key`.
 */
export function useLoad<T>(load: () => Promise<T>): LoadState<T> {
  const [state, setState] = useState<LoadState<T>>({ status: 'loading' })

  useEffect(() => {
    let cancelled = false // ignore the answer if the screen has gone away

    load()
      .then((data) => {
        if (!cancelled) setState({ status: 'ready', data })
      })
      .catch((caught: unknown) => {
        if (cancelled) return
        const message = caught instanceof ApiError ? caught.message : 'Something went wrong.'
        setState({ status: 'error', message })
      })

    return () => {
      cancelled = true
    }
  }, [load])

  return state
}