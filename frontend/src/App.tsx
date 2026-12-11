import { useEffect, useState } from 'react'
import { ApiError, getHealth } from './api/client'
import type { Upload } from './api/types'
import AnalyzePanel from './components/AnalyzePanel'
import UploadForm from './components/UploadForm'
import './components.css'
import { formatBytes } from './lib/format'

// The three things the status badge can show. A "union type": nothing else is allowed.
type BackendState =
  | { kind: 'checking' }
  | { kind: 'online' }
  | { kind: 'offline'; message: string }

function App() {
  const [backend, setBackend] = useState<BackendState>({ kind: 'checking' })
  const [upload, setUpload] = useState<Upload | null>(null)
  const [alreadyExisted, setAlreadyExisted] = useState(false)

  // Runs once when the page appears: ask the backend if it is alive.
  useEffect(() => {
    let cancelled = false // stops us from updating the screen after it has gone away

    getHealth()
      .then(() => {
        if (!cancelled) setBackend({ kind: 'online' })
      })
      .catch((error: unknown) => {
        if (cancelled) return
        const message = error instanceof ApiError ? error.message : 'Unknown error.'
        setBackend({ kind: 'offline', message })
      })

    return () => {
      cancelled = true
    }
  }, [])

  function handleUploaded(newUpload: Upload, existed: boolean) {
    setUpload(newUpload)
    setAlreadyExisted(existed)
  }

  return (
    <main className="page">
      <h1>LogLens</h1>
      <p className="subtitle">Log anomaly detection and root cause analysis</p>

      {backend.kind === 'checking' && (
        <span className="status status-checking">Checking the backend…</span>
      )}
      {backend.kind === 'online' && <span className="status status-online">Backend: online</span>}
      {backend.kind === 'offline' && (
        <span className="status status-offline">Backend: offline. {backend.message}</span>
      )}

      <UploadForm onUploaded={handleUploaded} />

      {upload !== null && (
        <section className="card" aria-live="polite">
          <h2>{alreadyExisted ? 'Already uploaded' : 'Upload saved'}</h2>
          <p>
            {upload.filename}: {formatBytes(upload.size_bytes)}, timezone {upload.source_timezone}
          </p>
          <p className="muted">Upload id {upload.id}</p>
        </section>
      )}

      {upload !== null && <AnalyzePanel key={upload.id} upload={upload} />}
    </main>
  )
}

export default App