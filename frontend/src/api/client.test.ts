import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, getHealth, requestAiParagraph, startAnalysis, uploadLog } from './client'

const fetchMock = vi.fn()

beforeEach(() => {
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
  fetchMock.mockReset()
})

// A JSON answer like the one the backend sends.
function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

// The arguments of the first fetch call.
function firstCall(): [string, RequestInit | undefined] {
  return fetchMock.mock.calls[0] as [string, RequestInit | undefined]
}

describe('getHealth', () => {
  it('reads the JSON answer from /api/v1/health', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ status: 'ok' }))
    expect(await getHealth()).toEqual({ status: 'ok' })
    expect(firstCall()[0]).toBe('/api/v1/health')
  })
})

describe('errors', () => {
  it('turns the API error body into an ApiError', async () => {
    fetchMock.mockResolvedValue(
      jsonResponse(
        {
          error: {
            code: 'INCIDENT_NOT_FOUND',
            message: 'Incident 9 not found',
            details: null,
            request_id: 'req-1',
          },
        },
        404,
      ),
    )
    const failure = await getHealth().catch((caught: unknown) => caught)
    expect(failure).toBeInstanceOf(ApiError)
    expect(failure).toMatchObject({
      status: 404,
      code: 'INCIDENT_NOT_FOUND',
      message: 'Incident 9 not found',
      requestId: 'req-1',
    })
  })

  it('explains an empty 502, which is what the Vite proxy sends when the backend is down', async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 502 }))
    const failure = await getHealth().catch((caught: unknown) => caught)
    expect(failure).toMatchObject({
      status: 502,
      code: 'HTTP_ERROR',
      message: 'The backend did not answer properly. Is it running?',
    })
  })

  it('reports the status when a client error is not JSON', async () => {
    fetchMock.mockResolvedValue(new Response('Not here', { status: 404 }))
    const failure = await getHealth().catch((caught: unknown) => caught)
    expect(failure).toMatchObject({ status: 404, message: 'The server answered 404.' })
  })

  it('reports a network error when the server cannot be reached', async () => {
    fetchMock.mockRejectedValue(new TypeError('Failed to fetch'))
    const failure = await getHealth().catch((caught: unknown) => caught)
    expect(failure).toBeInstanceOf(ApiError)
    expect(failure).toMatchObject({ status: 0, code: 'NETWORK_ERROR' })
  })
})

describe('uploadLog', () => {
  it('sends the file and the time zone, and reports a new upload for status 201', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ id: 1, filename: 'a.log' }, 201))
    const result = await uploadLog(new File(['hello'], 'a.log'), 'Asia/Calcutta')

    expect(result.alreadyExisted).toBe(false)
    expect(result.upload).toEqual({ id: 1, filename: 'a.log' })

    const [url, init] = firstCall()
    expect(url).toBe('/api/v1/uploads')
    expect(init?.method).toBe('POST')
    const form = init?.body as FormData
    expect(form.get('source_timezone')).toBe('Asia/Calcutta')
    expect((form.get('file') as File).name).toBe('a.log')
  })

  it('reports an existing upload for status 200', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ id: 1, filename: 'a.log' }, 200))
    const result = await uploadLog(new File(['hello'], 'a.log'), 'UTC')
    expect(result.alreadyExisted).toBe(true)
  })
})

describe('startAnalysis', () => {
  it('sends no body when no window size is given', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ id: 1 }, 202))
    await startAnalysis(5)
    const [url, init] = firstCall()
    expect(url).toBe('/api/v1/uploads/5/analyze')
    expect(init?.method).toBe('POST')
    expect(init?.body).toBeUndefined()
    expect(init?.headers).toBeUndefined()
  })

  it('sends the window size as JSON when one is given', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ id: 1 }, 202))
    await startAnalysis(5, 30)
    const [, init] = firstCall()
    expect(init?.body).toBe('{"window_seconds":30}')
    expect(init?.headers).toEqual({ 'Content-Type': 'application/json' })
  })
})

describe('requestAiParagraph', () => {
  it('uses POST on the explanation of the incident', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ incident_id: 7 }))
    await requestAiParagraph(7)
    const [url, init] = firstCall()
    expect(url).toBe('/api/v1/incidents/7/explanation')
    expect(init?.method).toBe('POST')
  })
})