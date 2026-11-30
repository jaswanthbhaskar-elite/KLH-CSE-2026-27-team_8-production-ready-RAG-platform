import { useEffect, useState } from 'react'

import { documentsApi } from '../../api/index.js'
import { scopeLabel } from '../../config/roles.js'
import { formatBytes, formatDateTime, plural } from '../../utils/format.js'
import Banner from '../common/Banner.jsx'
import Button from '../common/Button.jsx'
import CopyButton from '../common/CopyButton.jsx'
import { Modal } from '../common/Modal.jsx'
import Skeleton from '../common/Skeleton.jsx'

export default function DocumentDetails({ summary, onClose }) {
  const [state, setState] = useState({ status: 'loading', detail: null, error: null })

  useEffect(() => {
    const controller = new AbortController()
    documentsApi
      .get({ documentId: summary.document_id, signal: controller.signal })
      .then((detail) => setState({ status: 'ready', detail, error: null }))
      .catch((error) => {
        if (!controller.signal.aborted) setState({ status: 'error', detail: null, error })
      })
    return () => controller.abort()
  }, [summary.document_id])

  const doc = state.detail?.document ?? summary
  const chunks = state.detail?.chunks ?? []

  return (
    <Modal title={doc.filename} onClose={onClose} wide>
      <dl className="facts">
        <div><dt>Collection</dt><dd>{scopeLabel(doc.knowledge_scope)}</dd></div>
        <div><dt>Type</dt><dd>{doc.file_type.toUpperCase()}, {formatBytes(doc.file_size_bytes)}</dd></div>
        <div><dt>Contents</dt><dd>{doc.word_count.toLocaleString()} words, {plural(doc.chunk_count, 'passage')}{doc.page_count ? `, ${plural(doc.page_count, 'page')}` : ''}</dd></div>
        <div><dt>Uploaded</dt><dd>{formatDateTime(doc.uploaded_at)} by {doc.uploaded_by}</dd></div>
        <div><dt>Status</dt><dd>{doc.status}</dd></div>
        <div><dt>Document ID</dt><dd><CopyButton value={doc.document_id} label={doc.document_id} title="Copy document ID" /></dd></div>
      </dl>

      <h3 className="details__heading">Passages</h3>
      {state.status === 'loading' ? (
        <div className="details__skeleton"><Skeleton height={44} /><Skeleton height={44} /><Skeleton height={44} /></div>
      ) : null}
      {state.status === 'error' ? <Banner tone="danger" role="alert">{state.error.message}</Banner> : null}
      {state.status === 'ready' ? (
        <ol className="chunks">
          {chunks.map((chunk) => (
            <li key={chunk.chunk_id} className="chunk">
              <div className="chunk__head">
                <span>Passage {chunk.chunk_index + 1}</span>
                {chunk.page_number !== null ? <span className="tab">p. {chunk.page_number}</span> : null}
                <span className="chunk__words">{plural(chunk.word_count, 'word')}</span>
              </div>
              <p className="chunk__text">{chunk.text_preview}</p>
            </li>
          ))}
        </ol>
      ) : null}
      <div className="modal__actions">
        <Button onClick={onClose}>Close</Button>
      </div>
    </Modal>
  )
}
