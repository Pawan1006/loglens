// Small helpers that turn raw values into text for people.

/** A file size as text, for example 442714 becomes "432.3 KB". */
export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

/** A date from the API as text in UTC, for example "2026-03-01 10:05 UTC". */
export function formatDateTime(iso: string): string {
  return `${new Date(iso).toISOString().slice(0, 16).replace('T', ' ')} UTC`
}

/** Two dates from the API as one range. */
export function formatTimeRange(start: string, end: string): string {
  return `${formatDateTime(start)} to ${formatDateTime(end)}`
}

/** A score with two decimals, for example 0.9412 becomes "0.94". */
export function formatScore(score: number): string {
  return score.toFixed(2)
}