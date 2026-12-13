import { useEffect, useState } from 'react'
import { ApiError, getJob, startAnalysis } from '../api/client'
import type { Job, Upload } from '../api/types'
import { isFinished } from '../lib/jobs'
import JobProgress from './JobProgress'
import ResultsView from './ResultsView'

const POLL_INTERVAL_MS = 1000

interface AnalyzePanelProps {
  upload: Upload
  // An earlier analysis of this upload to show right away (opened from the history).
  initialJobId?: number | null
  // Called whenever the status of the job changes, so the page can refresh its history list.
  onStatusChange?: () => void
}

// The "Analyze" button for one upload, the progress of its job, and the results when it is done.
function AnalyzePanel({ upload, initialJobId = null, onStatusChange }: AnalyzePanelProps) {
  const [job, setJob] = useState<Job | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [pollError, setPollError] = useState<string | null>(null)

  // Opened from the history: load the earlier job. The Analyze button still works if this fails.
  useEffect(() => {
    if (initialJobId === null) return undefined

    let cancelled = false
    getJob(initialJobId)
      .then((earlier) => {
        if (!cancelled) setJob(earlier)
      })
      .catch((caught: unknown) => {
        if (cancelled) return
        setError(
          caught instanceof ApiError ? caught.message : 'Could not load the earlier analysis.',
        )
      })
    return () => {
      cancelled = true
    }
  }, [initialJobId])

  // Tell the page when the job changes status (queued, running, completed or failed).
  const status = job?.status ?? null
  useEffect(() => {
    if (status !== null) onStatusChange?.()
  }, [status, onStatusChange])

  // While a job is unfinished, wait a second and ask the server again.
  // The cleanup cancels the timer if the job changed or the screen went away.
  useEffect(() => {
    if (job === null || isFinished(job.status) || pollError !== null) return undefined

    const jobId = job.id
    let cancelled = false
    const timer = window.setTimeout(() => {
      getJob(jobId)
        .then((latest) => {
          if (!cancelled) setJob(latest)
        })
        .catch((caught: unknown) => {
          if (cancelled) return
          setPollError(
            caught instanceof ApiError ? caught.message : 'Lost contact with the server.',
          )
        })
    }, POLL_INTERVAL_MS)

    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [job, pollError])

  async function handleStart() {
    setBusy(true)
    setError(null)
    setPollError(null)
    try {
      // The server uses its default window size (60 seconds).
      setJob(await startAnalysis(upload.id))
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : 'Could not start the analysis.')
    } finally {
      setBusy(false)
    }
  }

  let label = 'Analyze this upload'
  if (busy) label = 'Starting…'
  else if (job !== null) label = 'Analyze again'

  return (
    <>
      <section className="card">
        <h2>Analyze</h2>
        <button className="primary" type="button" onClick={handleStart} disabled={busy}>
          {label}
        </button>
        {error !== null && <p className="error">{error}</p>}
        {job !== null && (
          <JobProgress job={job} pollError={pollError} onRetry={() => setPollError(null)} />
        )}
      </section>

      {/* The results appear by themselves once the job is completed. */}
      {job?.status === 'completed' && <ResultsView key={job.id} jobId={job.id} />}
    </>
  )
}

export default AnalyzePanel