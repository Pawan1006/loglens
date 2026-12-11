// Plain-language names for the evidence signals the ranking uses.

const SIGNAL_LABELS: Record<string, string> = {
  trace_first: 'First to fail in the failing traces',
  earliest_onset: 'Earliest to show trouble',
  detector_flagged: 'Flagged by the anomaly detector',
}

/** A readable name for a signal. Unknown signals are shown as they are. */
export function signalLabel(signal: string): string {
  return SIGNAL_LABELS[signal] ?? signal
}