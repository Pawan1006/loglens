import { useCallback } from 'react'
import { getIncident } from '../api/results'
import { useLoad } from '../hooks/useLoad'
import { formatScore, formatTimeRange } from '../lib/format'
import { barPercent, shortTitle } from '../lib/incident'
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
      <p className="eyebrow">Incident</p>
      <h2 className="incident-heading">{shortTitle(data.title)}</h2>
      <p className="incident-meta">
        <span className={`badge badge-severity-${data.severity}`}>{data.severity} severity</span>
        <span className="muted">{formatTimeRange(data.start_time, data.end_time)}</span>
      </p>
      <div className="affected">
        <span className="muted">Affected services:</span>
        <ul className="chips">
          {data.affected_services.map((service) => (
            <li className="chip" key={service}>
              {service}
            </li>
          ))}
        </ul>
      </div>

      <h3 className="section-title">Ranked hypotheses</h3>
      <p className="hint">
        These are ranked guesses based on the logs. They are not proof of the cause.
      </p>
      {data.hypotheses.length === 0 && <p>No hypotheses were produced for this incident.</p>}
      {data.hypotheses.map((hypothesis) => (
        <article
          className={hypothesis.rank === 1 ? 'hypothesis hypothesis-top' : 'hypothesis'}
          key={hypothesis.rank}
        >
          <div className="hypothesis-head">
            <h4>
              <span className="rank">#{hypothesis.rank}</span> {hypothesis.service}
            </h4>
            <span className={`badge badge-confidence-${hypothesis.confidence}`}>
              {hypothesis.confidence} confidence
            </span>
          </div>

          {/* The bar is only a picture of the number next to it, so it is hidden from
              screen readers except for its label. */}
          <div className="score-row">
            <div
              className="score-bar"
              role="img"
              aria-label={`Score ${formatScore(hypothesis.score)} out of 1`}
            >
              <div className="score-fill" style={{ width: `${barPercent(hypothesis.score)}%` }} />
            </div>
            <span className="score-text">score {formatScore(hypothesis.score)}</span>
          </div>

          <p className="hypothesis-text">{hypothesis.description}</p>

          {hypothesis.signals.length > 0 && (
            <ul className="signals">
              {hypothesis.signals.map((signal) => (
                <li key={signal.signal}>
                  <span className="signal-name">{signalLabel(signal.signal)}</span>
                  <span className="signal-math">
                    {formatScore(signal.value)} × weight {signal.weight} ={' '}
                    {formatScore(signal.contribution)}
                  </span>
                  {signal.detail !== '' && <span className="signal-detail">{signal.detail}</span>}
                </li>
              ))}
            </ul>
          )}
        </article>
      ))}
    </section>
  )
}

export default IncidentDetail