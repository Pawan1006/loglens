import { useEffect, useRef, useState } from 'react'
import { ApiError, deleteUpload } from '../api/client'
import type { Upload } from '../api/types'
import { formatBytes } from '../lib/format'
import './UploadSummary.css'

interface UploadSummaryProps {
  upload: Upload
  alreadyExisted: boolean
  // Called after the upload is gone, so the page can go back to the first screen.
  onDeleted: () => void
}

// The card that shows the saved upload, with a delete button that asks twice.
function UploadSummary({ upload, alreadyExisted, onDeleted }: UploadSummaryProps) {
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // When the user cancels, the focus goes back to the button that opened the question,
  // so keyboard users do not lose their place.
  const deleteButtonRef = useRef<HTMLButtonElement>(null)
  const wasConfirming = useRef(false)
  useEffect(() => {
    if (wasConfirming.current && !confirming) deleteButtonRef.current?.focus()
    wasConfirming.current = confirming
  }, [confirming])

  async function handleDelete() {
    setBusy(true)
    setError(null)
    try {
      await deleteUpload(upload.id)
      onDeleted() // this card disappears, so there is nothing more to update here
    } catch (caught) {
      if (caught instanceof ApiError && caught.code === 'UPLOAD_NOT_FOUND') {
        onDeleted() // already gone, which is what the user wanted
        return
      }
      // The backend's message is readable, for example "still being analyzed".
      setError(caught instanceof ApiError ? caught.message : 'The upload could not be deleted.')
      setBusy(false)
    }
  }

  return (
    <section className="card" aria-live="polite">
      <h2>{alreadyExisted ? 'Already uploaded' : 'Upload saved'}</h2>
      <p>
        {upload.filename}: {formatBytes(upload.size_bytes)}, timezone {upload.source_timezone}
      </p>
      <p className="muted">Upload id {upload.id}</p>

      <div className="upload-actions">
        {!confirming && (
          <button
            ref={deleteButtonRef}
            type="button"
            className="link-danger"
            onClick={() => {
              setConfirming(true)
              setError(null)
            }}
          >
            Delete this upload
          </button>
        )}

        {confirming && (
          <div className="confirm" role="group" aria-label="Confirm deleting this upload">
            <p>
              <strong>Delete this upload permanently?</strong> This removes the file and all its
              results: the timeline, incidents and explanations. Reports you already downloaded
              are not affected. It cannot be undone.
            </p>
            <div className="confirm-buttons">
              <button type="button" className="danger" onClick={handleDelete} disabled={busy}>
                {busy ? 'Deleting…' : 'Delete permanently'}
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
          </div>
        )}

        {error !== null && <p className="error">{error}</p>}
      </div>
    </section>
  )
}

export default UploadSummary