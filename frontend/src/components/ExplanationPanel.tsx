import { useCallback, useState } from 'react'
import { ApiError, getExplanation, requestAiParagraph } from '../api/client'
import type { ExplanationResponse } from '../api/types'
import { useLoad } from '../hooks/useLoad'
import { isLlamaModel } from '../lib/ai'
import './Explanation.css'

interface ExplanationPanelProps {
  incidentId: number
}

// The explanation of one incident. The rule-based part is always there and is the evidence.
// The AI paragraph is optional, comes from a local model, and is labeled as such.
// The parent gives it key=..., so choosing another incident starts it fresh.
function ExplanationPanel({ incidentId }: ExplanationPanelProps) {
  const load = useCallback(() => getExplanation(incidentId), [incidentId])
  const loaded = useLoad(load)

  // What the last "Explain with AI" click returned. It replaces the loaded data once present.
  const [latest, setLatest] = useState<ExplanationResponse | null>(null)
  const [asking, setAsking] = useState(false)
  const [askError, setAskError] = useState<string | null>(null)

  async function handleAsk() {
    setAsking(true)
    setAskError(null)
    try {
      setLatest(await requestAiParagraph(incidentId))
    } catch (caught) {
      setAskError(caught instanceof ApiError ? caught.message : 'The request failed.')
    } finally {
      setAsking(false)
    }
  }

  if (loaded.status === 'loading') {
    return <section className="card muted">Loading the explanation…</section>
  }
  if (loaded.status === 'error') {
    return <section className="card error">{loaded.message}</section>
  }

  const data = latest ?? loaded.data
  const rules = data.rule_based
  const ai = data.ai_paragraph
  const failedAttempt = data.last_attempt_status !== null && data.last_attempt_status !== 'ok'

  let buttonLabel = 'Explain with AI'
  if (asking) buttonLabel = 'Asking the local model…'
  else if (ai !== null) buttonLabel = 'Write it again'

  return (
    <section className="card explanation">
      <h2>Explanation</h2>
      <p>{rules.summary}</p>

      {rules.reasons.length > 0 && (
        <>
          <h3>Why this is the top hypothesis</h3>
          <ul className="explanation-list">
            {rules.reasons.map((reason) => (
              <li key={reason.text}>
                {reason.text}
                <span className="evidence-ids">[{reason.evidence.join(', ')}]</span>
              </li>
            ))}
          </ul>
        </>
      )}

      {rules.next_checks.length > 0 && (
        <>
          <h3>What to check next</h3>
          <ul className="explanation-list">
            {rules.next_checks.map((check) => (
              <li key={check}>{check}</li>
            ))}
          </ul>
        </>
      )}

      {rules.caveats.length > 0 && (
        <>
          <h3>Keep in mind</h3>
          <ul className="explanation-list">
            {rules.caveats.map((caveat) => (
              <li key={caveat}>{caveat}</li>
            ))}
          </ul>
        </>
      )}

      <details>
        <summary>Evidence behind this explanation ({data.facts.length} facts)</summary>
        <ul className="explanation-list">
          {data.facts.map((fact) => (
            <li key={fact.id}>
              <strong>{fact.id}</strong> {fact.text}
            </li>
          ))}
        </ul>
      </details>

      <div className="ai-box">
        <p className="ai-label">AI-written paragraph (optional)</p>

        {ai !== null && (
          <>
            <p>{ai.text}</p>
            <p className="hint">{ai.notice}</p>
            {isLlamaModel(ai.model) && <p className="hint">Built with Llama.</p>}
          </>
        )}

        {ai === null && data.last_attempt_status === null && !asking && (
          <p className="hint">Not requested yet. The explanation above works without it.</p>
        )}

        <button className="primary" type="button" onClick={handleAsk} disabled={asking}>
          {buttonLabel}
        </button>
        {asking && (
          <p className="hint">This runs on your computer and can take up to a minute.</p>
        )}
        {askError !== null && <p className="error">{askError}</p>}
        {data.problem !== null && (
          <p className="error">No AI paragraph this time: {data.problem}</p>
        )}
        {data.problem === null && failedAttempt && (
          <p className="hint">
            The latest attempt did not produce a paragraph (status: {data.last_attempt_status}).
            The explanation above is not affected.
          </p>
        )}
      </div>
    </section>
  )
}

export default ExplanationPanel