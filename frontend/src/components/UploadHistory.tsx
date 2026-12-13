import { useEffect, useRef, useState } from 'react'
import { ApiError, deleteUpload, listUploads } from '../api/client'
import type { UploadListItem } from '../api/types'
import { formatBytes, formatDateTime } from '../lib/format'
import './UploadHistory.css'

interface UploadHistoryProps {
  // The upload that is open on the page right now (it is marked in the list).
  selectedId: number | null
  // Change this number to load the list again.
  refreshKey: number
  onOpen: (item: UploadListItem) => void
  onDeleted: (uploadId: number) => void
}

// What the newest analysis of an upload is, in words.
function analysisLabel(item: UploadListItem): string {
  const job = item.latest_job
  if (job === null) return 'Not analyzed yet'
  switch (job.status) {
    case 'queued':
      return 'Waiting to be analyzed'
    case 'running':
      return 'Analyzing…'
    case 'completed':
      return 'Analyzed'
    case 'failed':
      return 'Analysis failed'
  }
}

interface HistoryRowProps {
  item: UploadListItem
  selected: boolean
  onOpen: (item: UploadListItem) => void
  onDeleted: (uploadId: number) => void
}

// One upload in the list, with Open and a delete button that asks twice.
function HistoryRow({ item, selected, onOpen, onDeleted }: HistoryRowProps) {
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // When the user cancels, the focus goes back to this row's Delete button.
  const deleteRef = useRef<HTMLButtonElement>(null)
  const wasConfirming = useRef(false)
  useEffect(() => {
    if (wasConfirming.current && !confirming) deleteRef.current?.focus()
    wasConfirming.current = confirming
  }, [confirming])

  async function handleDelete() {
    setBusy(true)
    setError(null)
    try {
      await deleteUpload(item.id)
      onDeleted(item.id) // the page reloads the list, so this row disappears
    } catch (caught) {
      if (caught instanceof ApiError && caught.code === 'UPLOAD_NOT_FOUND') {
        onDeleted(item.id) // already gone, which is what the user wanted
        return
      }
      setError(caught instanceof ApiError ? caught.message : 'The upload could not be deleted.')
      setBusy(false)
    }
  }

  return (
    <li className={selected ? 'history-row selected' : 'history-row'}>
      <div className="history-main">
        <strong>{item.filename}</strong>
        <span className="muted">
          {formatBytes(item.size_bytes)} · {formatDateTime(item.created_at)} ·{' '}
          {analysisLabel(item)}
        </span>
      </div>

      <div className="history-actions">
        {!confirming && (
          <>
            <button
              type="button"
              className="secondary"
              aria-label={`Open ${item.filename}`}
              onClick={() => onOpen(item)}
            >
              {selected ? 'Opened' : 'Open'}
            </button>
            <button
              type="button"
              className="link-danger"
              aria-label={`Delete ${item.filename}`}
              ref={deleteRef}
              onClick={() => {
                setConfirming(true)
                setError(null)
              }}
            >
              Delete
            </button>
          </>
        )}

        {confirming && (
          <div
            className="history-confirm"
            role="group"
            aria-label={`Confirm deleting ${item.filename}`}
          >
            <span>Delete permanently?</span>
            <button type="button" className="danger" onClick={handleDelete} disabled={busy}>
              {busy ? 'Deleting…' : 'Yes, delete'}
            </button>
            {/* Cancel has the focus first, so pressing Enter by reflex does not delete. */}
            <button
              type="button"
              className="secondary"
              onClick={() => setConfirming(false)}
              disabled={busy}
              autoFocus
            >
              Cancel
            </button>
          </div>
        )}
      </div>

      {error !== null && <p className="error">{error}</p>}
    </li>
  )
}

// The visitor's own uploads. Nothing is shown until there is at least one.
function UploadHistory({ selectedId, refreshKey, onOpen, onDeleted }: UploadHistoryProps) {
  const [items, setItems] = useState<UploadListItem[] | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)

  // Load the list, and again whenever refreshKey changes. The old list stays on screen
  // until the new one arrives, so the card does not flicker.
  useEffect(() => {
    let cancelled = false // ignore the answer if the screen has gone away

    listUploads()
      .then((data) => {
        if (cancelled) return
        setItems(data)
        setLoadError(null)
      })
      .catch((caught: unknown) => {
        if (cancelled) return
        setLoadError(caught instanceof ApiError ? caught.message : 'Could not load your uploads.')
      })

    return () => {
      cancelled = true
    }
  }, [refreshKey])

  if (items === null) {
    return loadError === null ? null : (
      <section className="card">
        <h2>Your uploads</h2>
        <p className="error">{loadError}</p>
      </section>
    )
  }
  if (items.length === 0) return null

  return (
    <section className="card">
      <h2>
        Your uploads
        <span className="count">{items.length}</span>
      </h2>
      <ul className="history-list">
        {items.map((item) => (
          <HistoryRow
            key={item.id}
            item={item}
            selected={item.id === selectedId}
            onOpen={onOpen}
            onDeleted={onDeleted}
          />
        ))}
      </ul>
      {loadError !== null && <p className="error">{loadError}</p>}
      <p className="hint">
        This list belongs to this browser. Other people cannot see your uploads, and you will not
        see this list if you clear your cookies or use another browser.
      </p>
    </section>
  )
}

export default UploadHistory