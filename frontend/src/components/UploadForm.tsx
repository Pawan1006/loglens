import { useState } from 'react'
import type { FormEvent } from 'react'
import { ApiError, uploadLog } from '../api/client'
import type { Upload } from '../api/types'

// The file picker only suggests these types. The server decides what it can read.
const ACCEPTED_FILES = '.log,.txt,.json,.jsonl,.csv'

interface UploadFormProps {
  // Called after the server accepted the file.
  onUploaded: (upload: Upload, alreadyExisted: boolean) => void
}

function UploadForm({ onUploaded }: UploadFormProps) {
  const [file, setFile] = useState<File | null>(null)
  const [timezone, setTimezone] = useState('UTC')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault() // stop the browser from reloading the page
    if (file === null) {
      setError('Choose a log file first.')
      return
    }
    setBusy(true)
    setError(null)
    try {
      const result = await uploadLog(file, timezone.trim() || 'UTC')
      onUploaded(result.upload, result.alreadyExisted)
    } catch (caught) {
      // ApiError messages come from the backend and are already readable.
      setError(caught instanceof ApiError ? caught.message : 'The upload failed.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="card" onSubmit={handleSubmit}>
      <h2>Upload a log file</h2>

      <label className="field">
        <span className="field-label">Log file</span>
        <input
          type="file"
          accept={ACCEPTED_FILES}
          onChange={(event) => setFile(event.target.files?.[0] ?? null)}
        />
        <p className="hint">LOG, TXT, JSON, JSONL or CSV.</p>
      </label>

      <label className="field">
        <span className="field-label">Timezone of timestamps that have none</span>
        <input type="text" value={timezone} onChange={(event) => setTimezone(event.target.value)} />
        <p className="hint">For example UTC or Asia/Kolkata.</p>
      </label>

      <button className="primary" type="submit" disabled={busy}>
        {busy ? 'Uploading…' : 'Upload'}
      </button>
      {error !== null && <p className="error">{error}</p>}
    </form>
  )
}

export default UploadForm