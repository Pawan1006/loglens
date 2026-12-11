import { useCallback } from 'react'
import { getIncident } from '../api/results'
import { useLoad } from '../hooks/useLoad'
import { formatScore, formatTimeRange } from '../lib/format'
import { signalLabel } from '../lib/signals'

interface IncidentDetailProps {
  incidentId: number
}

// One incident with its ranked hypotheses and the evidence signals behind each score.
// The parent gives it key={incidentId}, so choosing another incident starts it fresh.
function IncidentDetail({ incidentId }: IncidentDetailProps) {
  const load = useCallback(() => getIncident(incidentId), [incidentId])
  const incident = useLoad(load)

  if (incident.status === 'loading') {
    return <section className="card muted">Loading the incident…</section>
  }
  if (incident.status === 'error') {
    return <section className="card error">{incident.message}</section>
  }

  const data = incident.data
  return (
    <section className="card">
      <h2>{data.title}</h2>
      <p>
        <span className={`badge badge-severity-${data.severity}`}>{data.severity} severity</span>
        <span className="muted">{formatTimeRange(data.start_time, data.end_time)}</span>
      </p>
      <p>Affected services: {data.affected_services.join(', ')}</p>

      <h3>Ranked hypotheses</h3>
      <p className="hint">
        These are ranked guesses based on the logs. They are not proof of the cause.
      </p>
      {data.hypotheses.length === 0 && <p>No hypotheses were produced for this incident.</p>}
      {data.hypotheses.map((hypothesis) => (
        <div className="hypothesis" key={hypothesis.rank}>
          <h3>
            #{hypothesis.rank} {hypothesis.service}{' '}
            <span className="badge">{hypothesis.confidence} confidence</span>
            <span className="muted">score {formatScore(hypothesis.score)}</span>
          </h3>
          <p>{hypothesis.description}</p>
          {hypothesis.signals.length > 0 && (
            <ul className="signals">
              {hypothesis.signals.map((signal) => (
                <li key={signal.signal}>
                  {signalLabel(signal.signal)}: {formatScore(signal.value)} × weight {signal.weight}{' '}
                  = {formatScore(signal.contribution)}
                  {signal.detail !== '' && ` (${signal.detail})`}
                </li>
              ))}
            </ul>
          )}
        </div>
      ))}
    </section>
  )
}

export default IncidentDetail