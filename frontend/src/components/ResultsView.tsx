import { useCallback, useState } from 'react'
import { getIncidents } from '../api/results'
import { useLoad } from '../hooks/useLoad'
import ExplanationPanel from './ExplanationPanel'
import IncidentDetail from './IncidentDetail'
import IncidentList from './IncidentList'
import ReportActions from './ReportActions'
import './Results.css'
import TimelineChart from './TimelineChart'

interface ResultsViewProps {
  jobId: number
}

// The results of one finished job: the report links, the timeline, the incidents, and the
// detail of the selected one. The parent gives it key={jobId}, so a new job starts fresh.
function ResultsView({ jobId }: ResultsViewProps) {
  const load = useCallback(() => getIncidents(jobId), [jobId])
  const incidents = useLoad(load)
  const [selectedId, setSelectedId] = useState<number | null>(null)

  // With exactly one incident there is nothing to choose, so it is shown right away.
  let shownId = selectedId
  if (shownId === null && incidents.status === 'ready' && incidents.data.length === 1) {
    shownId = incidents.data[0].id
  }

  return (
    <>
      <ReportActions jobId={jobId} />
      <TimelineChart jobId={jobId} />

      <section className="card">
        <h2>Incidents</h2>
        {incidents.status === 'loading' && <p className="muted">Loading the incidents…</p>}
        {incidents.status === 'error' && <p className="error">{incidents.message}</p>}
        {incidents.status === 'ready' && incidents.data.length === 0 && (
          <p>LogLens found no incidents in this log.</p>
        )}
        {incidents.status === 'ready' && incidents.data.length > 0 && (
          <IncidentList
            incidents={incidents.data}
            selectedId={shownId}
            onSelect={setSelectedId}
          />
        )}
      </section>

      {shownId !== null && (
        <>
          <IncidentDetail key={`detail-${shownId}`} incidentId={shownId} />
          <ExplanationPanel key={`explanation-${shownId}`} incidentId={shownId} />
        </>
      )}
    </>
  )
}

export default ResultsView