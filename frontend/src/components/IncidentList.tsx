import type { IncidentSummary } from '../api/resultTypes'
import { formatTimeRange } from '../lib/format'

interface IncidentListProps {
  incidents: IncidentSummary[]
  selectedId: number | null
  onSelect: (incidentId: number) => void
}

// One button per incident. The selected one is marked with aria-pressed.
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
            <p className="incident-title">{incident.title}</p>
            <span className={`badge badge-severity-${incident.severity}`}>
              {incident.severity} severity
            </span>
            <span className="muted">
              {formatTimeRange(incident.start_time, incident.end_time)}
            </span>
            {incident.top_hypothesis !== null && (
              <p className="hint">
                Top hypothesis: {incident.top_hypothesis.service} (
                {incident.top_hypothesis.confidence} confidence)
              </p>
            )}
          </button>
        </li>
      ))}
    </ul>
  )
}

export default IncidentList