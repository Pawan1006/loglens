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

  // How many incidents there are, once we know.
  const count = incidents.status === 'ready' ? incidents.data.length : null

  // With exactly one incident there is nothing to choose, so it is shown right away
  // and the list card (which would only repeat it) is left out.
  let shownId = selectedId
  if (shownId === null && incidents.status === 'ready' && incidents.data.length === 1) {
    shownId = incidents.data[0].id
  }
  const showListCard = count !== 1

  return (
    <>
      <ReportActions jobId={jobId} />
      <TimelineChart jobId={jobId} />

      {showListCard && (
        <section className="card">
          <h2>
            Incidents
            {count !== null && <span className="count">{count}</span>}
          </h2>
          {incidents.status === 'loading' && <p className="muted">Loading the incidents…</p>}
          {incidents.status === 'error' && <p className="error">{incidents.message}</p>}
          {incidents.status === 'ready' && incidents.data.length === 0 && (
            <div className="empty">
              <p>
                <strong>No incidents found.</strong>
              </p>
              <p className="hint">
                LogLens did not see a group of unusual moments in this log. If you expected one,
                check the timeline above, and check the time zone you chose when you uploaded.
              </p>
            </div>
          )}
          {incidents.status === 'ready' && incidents.data.length > 1 && (
            <IncidentList
              incidents={incidents.data}
              selectedId={shownId}
              onSelect={setSelectedId}
            />
          )}
        </section>
      )}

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