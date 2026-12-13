// Small helpers for showing incidents. They are plain functions, so they are easy to test.

// The backend title ends with the time range in brackets, for example
// "Anomalies in api-gateway (2026-03-01 10:05 to 2026-03-01 10:07 UTC)".
// The screen shows the time range on its own line, so the title drops that part.
export function shortTitle(title: string): string {
  return title.replace(/\s*\([^()]*\bUTC\)\s*$/, '')
}

// A score runs from 0 to 1. A bar needs a whole percent between 0 and 100.
export function barPercent(score: number): number {
  if (!Number.isFinite(score)) return 0
  return Math.round(Math.min(1, Math.max(0, score)) * 100)
}