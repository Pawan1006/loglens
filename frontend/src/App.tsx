import { useCallback, useEffect, useState } from 'react'
import { ApiError, getHealth } from './api/client'
import type { Upload, UploadListItem } from './api/types'
import AnalyzePanel from './components/AnalyzePanel'
import HelpGuide from './components/HelpGuide'
import ThemeToggle from './components/ThemeToggle'
import UploadForm from './components/UploadForm'
import UploadHistory from './components/UploadHistory'
import UploadSummary from './components/UploadSummary'
import './components.css'

// The three things the status badge can show. A "union type": nothing else is allowed.
type BackendState =
  | { kind: 'checking' }
  | { kind: 'online' }
  | { kind: 'offline'; message: string }

// The LogLens mark: a magnifying lens with a small pulse line. Purely decorative, so it is
// hidden from screen readers (the name "LogLens" is already in the heading next to it).
function Logo() {
  return (
    <svg className="logo" viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <rect width="32" height="32" rx="8" fill="#2563eb" />
      <circle cx="14.5" cy="14.5" r="7" fill="none" stroke="#ffffff" strokeWidth="2.5" />
      <path d="M20 20 L26 26" stroke="#ffffff" strokeWidth="2.5" strokeLinecap="round" />
      <path
        d="M10.5 15 H12.8 L14.2 11.8 L16.2 17.8 L17.6 15 H18.8"
        fill="none"
        stroke="#ffffff"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  )
}

// What the user gets. Every line here is something LogLens really does.
const BENEFITS = [
  'A timeline of errors with the unusual moments marked.',
  'Incidents with ranked likely causes and the evidence behind each one.',
  'A report to download as HTML, Markdown or JSON.',
  'An optional AI summary from a model on your own computer. Everything works without it.',
]

function App() {
  const [backend, setBackend] = useState<BackendState>({ kind: 'checking' })
  const [upload, setUpload] = useState<Upload | null>(null)
  const [alreadyExisted, setAlreadyExisted] = useState(false)
  // The earlier analysis to show when an upload is opened from the history.
  const [openedJobId, setOpenedJobId] = useState<number | null>(null)
  // Bumped whenever the history list should be loaded again.
  const [historyKey, setHistoryKey] = useState(0)
  // The Help guide replaces the home screen on the page. The home screen is only hidden, never
  // removed, so an analysis that is running keeps going while the guide is open.
  const [showHelp, setShowHelp] = useState(false)

  const refreshHistory = useCallback(() => setHistoryKey((key) => key + 1), [])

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
    setOpenedJobId(null)
    refreshHistory()
  }

  // The user chose an earlier upload in the history: show it with its newest analysis.
  function handleOpen(item: UploadListItem) {
    setUpload(item)
    setAlreadyExisted(true)
    setOpenedJobId(item.latest_job?.id ?? null)
  }

  // An upload was deleted, from its own card or from the history list.
  function handleDeleted(uploadId: number) {
    if (upload?.id === uploadId) setUpload(null)
    refreshHistory()
  }

  const isFirstVisit = upload === null

  return (
    <main className="page">
      <header className="app-header">
        <div className="brand">
          <Logo />
          <div>
            <h1>LogLens</h1>
            <p className="subtitle">Log anomaly detection and root cause analysis</p>
          </div>
        </div>

        <div className="header-right">
          {backend.kind === 'checking' && (
            <span className="status status-checking">Checking the backend…</span>
          )}
          {backend.kind === 'online' && (
            <span className="status status-online">Backend: online</span>
          )}
          {backend.kind === 'offline' && (
            <span className="status status-offline">Backend: offline</span>
          )}
          <ThemeToggle />
          <button type="button" className="secondary" onClick={() => setShowHelp(!showHelp)}>
            {showHelp ? 'Back to LogLens' : 'Help'}
          </button>
        </div>
      </header>

      {/* When the backend is down, say how to start it. */}
      {backend.kind === 'offline' && (
        <div className="notice" role="alert">
          <p>
            <strong>LogLens cannot reach its backend.</strong> Start it in a terminal inside the
            backend folder, with the virtual environment active, then reload this page:
          </p>
          <p>
            <code>python -m uvicorn app.main:app --reload</code>
          </p>
          <p className="hint">Details: {backend.message}</p>
        </div>
      )}

      {showHelp && <HelpGuide />}

      <div className="home-view" hidden={showHelp}>
        {/* Before the first upload: what LogLens does and what happens next. */}
        {isFirstVisit && (
          <>
            <section className="hero">
              <h2>Find out what broke, and where to look first</h2>
              <p>
                Add a log file. LogLens finds the unusual moments, groups the errors, and ranks
                the services most likely involved. Everything runs on your computer.
              </p>
            </section>

            <ol className="how-steps">
              <li>
                <span className="step-number">1</span>
                Add your log
              </li>
              <li>
                <span className="step-number">2</span>
                Let LogLens look for trouble
              </li>
              <li>
                <span className="step-number">3</span>
                Read the ranked findings
              </li>
            </ol>
          </>
        )}

        {/* The upload form always stays in the same place, so it keeps its state when the
            layout around it changes. Only the "what you get" card comes and goes. */}
        <div className={isFirstVisit ? 'start-grid' : undefined}>
          <UploadForm onUploaded={handleUploaded} />

          {isFirstVisit && (
            <aside className="card benefits">
              <h2>What you get</h2>
              <ul>
                {BENEFITS.map((text) => (
                  <li key={text}>
                    <span className="tick" aria-hidden="true">
                      ✓
                    </span>
                    {text}
                  </li>
                ))}
              </ul>
            </aside>
          )}
        </div>

        {/* The visitor's own earlier uploads. Nothing shows until there is at least one. */}
        <UploadHistory
          selectedId={upload?.id ?? null}
          refreshKey={historyKey}
          onOpen={handleOpen}
          onDeleted={handleDeleted}
        />

        {upload !== null && (
          <UploadSummary
            key={`summary-${upload.id}`}
            upload={upload}
            alreadyExisted={alreadyExisted}
            onDeleted={() => handleDeleted(upload.id)}
          />
        )}

        {upload !== null && (
          <AnalyzePanel
            key={`analyze-${upload.id}`}
            upload={upload}
            initialJobId={openedJobId}
            onStatusChange={refreshHistory}
          />
        )}
      </div>

      <footer className="app-footer">
        Your logs stay on this computer, and common secrets such as emails and tokens are masked
        before anything is stored. Results are ranked hypotheses, not proof.
      </footer>
    </main>
  )
}

export default App