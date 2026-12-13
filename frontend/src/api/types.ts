// The shapes of what the LogLens API returns.
// They mirror the backend's response models, so a typo in a field name is caught by the editor.

/** The error body every failed API call returns. */
export interface ApiErrorBody {
  error: {
    code: string
    message: string
    details: Record<string, unknown>
    request_id: string | null
  }
}

export interface Health {
  status: string
}

/** The status values of an analysis job. */
export type JobStatus = 'queued' | 'running' | 'completed' | 'failed'

export interface Job {
  id: number
  upload_id: number
  status: JobStatus
  stage: string | null
  progress: number // 0 to 100
  error_message: string | null
  parameters: Record<string, unknown> | null
  created_at: string // a date as text, e.g. "2026-03-01T10:15:00Z"
  started_at: string | null
  finished_at: string | null
}

export interface Reason {
  text: string
  evidence: string[] // ids of facts, such as "E2"
}

/** The rule-based explanation: always present, and the source of truth. */
export interface RuleExplanation {
  summary: string
  top_service: string
  reasons: Reason[]
  next_checks: string[]
  caveats: string[]
}

export interface Fact {
  id: string
  text: string
}

/** The paragraph written by the local AI model. It may be wrong. */
export interface AiParagraph {
  text: string
  model: string
  created_at: string
  ai_generated: boolean
  notice: string
}

/** How the latest request for an AI paragraph ended. */
export type AttemptStatus = 'ok' | 'fallback' | 'failed'

export interface ExplanationResponse {
  incident_id: number
  rule_based: RuleExplanation
  facts: Fact[]
  ai_paragraph: AiParagraph | null
  last_attempt_status: AttemptStatus | null
  problem: string | null
}


/** An uploaded log file, as the API returns it. The server's folders are never exposed. */
export interface Upload {
  id: number
  filename: string
  size_bytes: number
  sha256: string
  format: string | null
  source_timezone: string
  status: string
  created_at: string
}


/** The newest analysis of an upload, as the upload list shows it. */
export interface LatestJob {
  id: number
  status: JobStatus
  finished_at: string | null
}

/** An upload in the list, with its newest analysis (null if it was never analyzed). */
export interface UploadListItem extends Upload {
  latest_job: LatestJob | null
}

/** Facts about this server that the Help page shows (limits and settings). */
export interface AppInfo {
  max_upload_size_mb: number
  max_uploads_per_visitor: number
  max_active_jobs_per_visitor: number
  session_days: number
  ai_model: string
}