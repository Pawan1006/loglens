import { reportUrl } from '../api/reports'
import './Report.css'

interface ReportActionsProps {
  jobId: number
}

// The report card of a finished job: a way to read the report and ways to keep it.
function ReportActions({ jobId }: ReportActionsProps) {
  return (
    <section className="card">
      <h2>Report</h2>
      <p className="hint">
        The timeline, the incidents with their evidence, and the limitations, as one file. It never
        calls the AI model: an AI paragraph is included only if you already asked for one.
      </p>
      <div className="report-links">
        {/* A new tab, and rel="noopener noreferrer" so that tab cannot reach back into this one. */}
        <a
          className="main-link"
          href={reportUrl(jobId, 'html', true)}
          target="_blank"
          rel="noopener noreferrer"
        >
          View report
        </a>
        <a href={reportUrl(jobId, 'html')} download>
          Download HTML
        </a>
        <a href={reportUrl(jobId, 'md')} download>
          Download Markdown
        </a>
        <a href={reportUrl(jobId, 'json')} download>
          Download JSON
        </a>
      </div>
    </section>
  )
}

export default ReportActions