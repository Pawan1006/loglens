import type { Job } from '../api/types'
import { describeJob } from '../lib/jobs'
import './JobProgress.css'

interface JobProgressProps {
  job: Job
  pollError: string | null // set when asking the server for an update failed
  onRetry: () => void
}

// Shows one job: a status line, a progress bar and any error. It does no fetching itself.
function JobProgress({ job, pollError, onRetry }: JobProgressProps) {
  return (
    <div className="job">
      <p className="job-status" aria-live="polite">
        {describeJob(job)}
      </p>
      <progress value={job.progress} max={100} aria-label="Analysis progress" />
      <p className="hint">
        {job.progress}% · job {job.id}
      </p>

      {job.status === 'failed' && job.error_message !== null && (
        <p className="error">{job.error_message}</p>
      )}
      {pollError !== null && (
        <p className="error">
          {pollError}{' '}
          <button type="button" onClick={onRetry}>
            Try again
          </button>
        </p>
      )}
    </div>
  )
}

export default JobProgress