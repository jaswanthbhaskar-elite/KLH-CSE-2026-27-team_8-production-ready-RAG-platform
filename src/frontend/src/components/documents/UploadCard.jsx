import { FileUp, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { documentsApi } from '../../api/index.js'
import { SCOPES } from '../../config/roles.js'
import { formatBytes, fileExtension } from '../../utils/format.js'
import Banner from '../common/Banner.jsx'
import Button from '../common/Button.jsx'

export const MAX_BYTES = 10 * 1024 * 1024
const ALLOWED = ['.pdf', '.txt']

export function checkFile(file) {
  if (!ALLOWED.includes(fileExtension(file.name))) return 'Only PDF and TXT files can be uploaded.'
  if (file.size === 0) return 'This file is empty.'
  if (file.size > MAX_BYTES) return `This file is ${formatBytes(file.size)}. The limit is 10 MB.`
  return null
}

/** phase: idle | uploading | processing | done | failed */
export default function UploadCard({ onUploaded }) {
  const [file, setFile] = useState(null)
  const [scope, setScope] = useState(SCOPES[0].id)
  const [phase, setPhase] = useState('idle')
  const [progress, setProgress] = useState(0)
  const [message, setMessage] = useState(null)
  const [result, setResult] = useState(null)
  const [dragging, setDragging] = useState(false)
  const input = useRef(null)
  const job = useRef(null)

  useEffect(() => () => job.current?.abort(), [])

  function pick(next) {
    if (!next) return
    const problem = checkFile(next)
    setResult(null)
    setPhase(problem ? 'failed' : 'idle')
    setMessage(problem)
    setFile(problem ? null : next)
  }

  function reset() {
    setFile(null)
    setPhase('idle')
    setProgress(0)
    setMessage(null)
    if (input.current) input.current.value = ''
  }

  async function start() {
    if (!file) return
    setPhase('uploading')
    setProgress(0)
    setMessage(null)
    job.current = documentsApi.upload({
      scope,
      file,
      onProgress: ({ loaded, total, done }) => {
        setProgress(total ? loaded / total : 0)
        if (done) setPhase('processing')
      },
    })
    try {
      const body = await job.current.promise
      setResult(body)
      setPhase('done')
      setFile(null)
      if (input.current) input.current.value = ''
      onUploaded(body)
    } catch (error) {
      setPhase(error?.kind === 'aborted' ? 'idle' : 'failed')
      setMessage(error?.kind === 'aborted' ? null : error?.message ?? 'The upload failed.')
    } finally {
      job.current = null
    }
  }

  const working = phase === 'uploading' || phase === 'processing'

  return (
    <section className="upload" aria-label="Upload a document">
      <div
        className={`dropzone ${dragging ? 'dropzone--drag' : ''}`}
        onDragOver={(event) => { event.preventDefault(); setDragging(true) }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault()
          setDragging(false)
          if (!working) pick(event.dataTransfer.files?.[0])
        }}
      >
        <FileUp size={20} aria-hidden="true" />
        <div className="dropzone__text">
          {file ? (
            <>
              <strong className="dropzone__file">{file.name}</strong>
              <span>{formatBytes(file.size)}</span>
            </>
          ) : (
            <>
              <strong>Drop a PDF or TXT file here</strong>
              <span>or choose one from your computer. Up to 10 MB.</span>
            </>
          )}
        </div>
        <input
          ref={input}
          id="upload-file"
          className="sr-only"
          type="file"
          accept=".pdf,.txt,application/pdf,text/plain"
          disabled={working}
          onChange={(event) => pick(event.target.files?.[0])}
        />
        {file && !working ? (
          <button type="button" className="icon-btn icon-btn--sm" aria-label="Remove file" onClick={reset}>
            <X size={15} aria-hidden="true" />
          </button>
        ) : null}
        {!file ? (
          <label htmlFor="upload-file" className={`btn ${working ? 'btn--disabled' : ''}`}>
            Choose file
          </label>
        ) : null}
      </div>

      <div className="upload__row">
        <div className="field">
          <label htmlFor="upload-scope" className="field__label">Collection</label>
          <select id="upload-scope" className="select" value={scope} onChange={(event) => setScope(event.target.value)} disabled={working}>
            {SCOPES.map((item) => (
              <option key={item.id} value={item.id}>{item.label}</option>
            ))}
          </select>
        </div>
        <Button variant="primary" onClick={start} disabled={!file || working}>
          {phase === 'uploading' ? 'Uploading' : phase === 'processing' ? 'Processing' : 'Upload'}
        </Button>
        {working ? (
          <Button variant="ghost" onClick={() => job.current?.abort()} disabled={phase === 'processing'}>
            Cancel
          </Button>
        ) : null}
      </div>

      {working ? (
        <div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={phase === 'processing' ? undefined : Math.round(progress * 100)} aria-label="Upload progress">
          <div className={`progress__bar ${phase === 'processing' ? 'progress__bar--busy' : ''}`} style={{ width: phase === 'processing' ? '100%' : `${Math.round(progress * 100)}%` }} />
          <p className="progress__text">
            {phase === 'processing' ? 'Upload complete. The server is extracting and splitting the text.' : `Uploading ${Math.round(progress * 100)}%`}
          </p>
        </div>
      ) : null}

      {phase === 'failed' && message ? <Banner tone="danger" role="alert">{message}</Banner> : null}
      {phase === 'done' && result ? (
        <Banner tone="success" role="status">
          <strong>{result.filename}</strong> was stored in {result.chunk_count} passages
          {result.page_count ? ` from ${result.page_count} pages` : ''}. It becomes searchable after you rebuild the search index.
        </Banner>
      ) : null}
    </section>
  )
}
