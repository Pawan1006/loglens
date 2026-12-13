import type { IncidentSummary } from '../api/resultTypes'
import { formatTimeRange } from '../lib/format'
import { shortTitle } from '../lib/incident'

interface IncidentListProps {
  incidents: IncidentSummary[]
  selectedId: number | null
  onSelect: (incidentId: number) => void
}

// One button per incident. The selected one is marked with aria-pressed.
// Inside a button only <span> is allowed (not <p>), so every part is a span.
function IncidentList({ incidents, selectedId, onSelect }: IncidentListProps) {
  return (
    <ul className="incident-list">
      {incidents.map((incident) => (
        <li key={incident.id}>
          <button
            type="button"
            className="incident-item"
            aria-pressed={incident.id === selectedId}
            onClick={() => onSelect(incident.id)}
          >
            <span className="incident-title">{shortTitle(incident.title)}</span>
            <span className="incident-meta">
              <span className={`badge badge-severity-${incident.severity}`}>
                {incident.severity} severity
              </span>
              <span className="muted">
                {formatTimeRange(incident.start_time, incident.end_time)}
              </span>
            </span>
            {incident.top_hypothesis !== null && (
              <span className="hint incident-top">
                Top hypothesis: {incident.top_hypothesis.service} (
                {incident.top_hypothesis.confidence} confidence)
              </span>
            )}
          </button>
        </li>
      ))}
    </ul>
  )
}

export default IncidentList