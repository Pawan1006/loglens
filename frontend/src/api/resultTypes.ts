// The shapes of the results endpoints (incidents, hypotheses and the timeline).

export interface TopHypothesis {
  service: string
  confidence: string // low, medium or high
  score: number
}

/** One line of the incident list. */
export interface IncidentSummary {
  id: number
  title: string
  severity: string // low, medium or high
  start_time: string
  end_time: string
  affected_services: string[]
  top_hypothesis: TopHypothesis | null
}

/** One piece of evidence behind a hypothesis score. */
export interface Signal {
  signal: string
  value: number
  weight: number
  contribution: number
  detail: string
}

export interface Hypothesis {
  rank: number // 1 is the most likely guess
  service: string
  description: string
  score: number
  confidence: string
  signals: Signal[]
}

/** One incident with all its ranked hypotheses. */
export interface IncidentFull {
  id: number
  job_id: number
  title: string
  severity: string
  start_time: string
  end_time: string
  affected_services: string[]
  hypotheses: Hypothesis[]
  evidence: Record<string, unknown>
}

/** All services added together, for one time window. */
export interface TimelinePoint {
  window_start: string
  entry_count: number
  error_count: number
  warning_count: number
}

export interface TimelineAnomaly {
  service: string
  metric: string
  window_start: string
  window_end: string
  observed_value: number
  baseline_value: number
  score: number
  severity: string
  detector: string
}

export interface IncidentSpan {
  id: number
  title: string
  severity: string
  start_time: string
  end_time: string
}

export interface Timeline {
  job_id: number
  window_seconds: number | null
  points: TimelinePoint[]
  anomalies: TimelineAnomaly[]
  incidents: IncidentSpan[]
}