// A small typed client for the LogLens API.
// Pages call these functions and never use fetch directly.
// The URLs are relative ("/api/v1/..."): in development, Vite forwards them to the backend.

import type {
  ApiErrorBody,
  AppInfo,
  ExplanationResponse,
  Health,
  Job,
  Upload,
  UploadListItem,
} from './types'

export const API_PREFIX = '/api/v1'

/** An error from the API, with the backend's error code (such as INCIDENT_NOT_FOUND). */
export class ApiError extends Error {
  status: number
  code: string
  requestId: string | null

  constructor(status: number, code: string, message: string, requestId: string | null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.requestId = requestId
  }
}

/** Read the error body of a failed response. Falls back to a generic error if it is not JSON. */
async function toApiError(response: Response): Promise<ApiError> {
  try {
    const body = (await response.json()) as ApiErrorBody
    return new ApiError(
      response.status,
      body.error.code,
      body.error.message,
      body.error.request_id,
    )
  } catch {
    // Not our JSON error format. In development this happens when the Vite proxy cannot
    // reach the backend: it answers with an empty 500 or 502.
    const message =
      response.status >= 500
        ? 'The backend did not answer properly. Is it running?'
        : `The server answered ${response.status}.`
    return new ApiError(response.status, 'HTTP_ERROR', message, null)
  }
}

/** Send a request. Returns the response if it succeeded, and throws ApiError otherwise. */
async function send(path: string, init?: RequestInit): Promise<Response> {
  let response: Response
  try {
    response = await fetch(`${API_PREFIX}${path}`, init)
  } catch {
    // fetch only throws when the server cannot be reached at all.
    throw new ApiError(
      0,
      'NETWORK_ERROR',
      'Could not reach the LogLens server. Is the backend running?',
      null,
    )
  }
  if (!response.ok) {
    throw await toApiError(response)
  }
  return response
}

/** Send a request and return the JSON answer, typed as T. Throws ApiError on any failure. */
export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await send(path, init)
  return (await response.json()) as T
}

export function getHealth(): Promise<Health> {
  return request<Health>('/health')
}

export interface UploadResult {
  upload: Upload
  alreadyExisted: boolean // true if the server already had this exact file
}

/** Upload a log file. The server answers 201 for a new file and 200 for one it already has. */
export async function uploadLog(file: File, sourceTimezone: string): Promise<UploadResult> {
  const form = new FormData()
  form.append('file', file)
  form.append('source_timezone', sourceTimezone)
  // No Content-Type header here: the browser sets it, including the multipart boundary.
  const response = await send('/uploads', { method: 'POST', body: form })
  return { upload: (await response.json()) as Upload, alreadyExisted: response.status === 200 }
}

/** Queue an analysis of an upload. Optionally set the window size in seconds. */
export function startAnalysis(uploadId: number, windowSeconds?: number): Promise<Job> {
  const body =
    windowSeconds === undefined ? undefined : JSON.stringify({ window_seconds: windowSeconds })
  return request<Job>(`/uploads/${uploadId}/analyze`, {
    method: 'POST',
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body,
  })
}

export function getJob(jobId: number): Promise<Job> {
  return request<Job>(`/jobs/${jobId}`)
}

/** The rule-based explanation of an incident, plus the newest AI paragraph if there is one. */
export function getExplanation(incidentId: number): Promise<ExplanationResponse> {
  return request<ExplanationResponse>(`/incidents/${incidentId}/explanation`)
}

/** Ask the local AI model for a paragraph. This is slow: it can take tens of seconds. */
export function requestAiParagraph(incidentId: number): Promise<ExplanationResponse> {
  return request<ExplanationResponse>(`/incidents/${incidentId}/explanation`, { method: 'POST' })
}

/**
 * Delete an upload with all its results and files. This cannot be undone.
 * The server answers 204 with no body, so this uses send() and never reads JSON.
 */
export async function deleteUpload(uploadId: number): Promise<void> {
  await send(`/uploads/${uploadId}`, { method: 'DELETE' })
}


/** The visitor's own uploads, newest first, each with its newest analysis. */
export function listUploads(): Promise<UploadListItem[]> {
  return request<UploadListItem[]>('/uploads')
}

/** The limits and settings of this server, for the Help page. */
export function getInfo(): Promise<AppInfo> {
  return request<AppInfo>('/info')
}