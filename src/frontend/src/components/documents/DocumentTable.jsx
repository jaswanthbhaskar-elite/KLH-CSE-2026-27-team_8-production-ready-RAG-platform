import { FileText, Trash2 } from 'lucide-react'

import { scopeLabel } from '../../config/roles.js'
import { formatBytes, formatRelativeTime, plural } from '../../utils/format.js'
import Badge from '../common/Badge.jsx'
import { IconButton } from '../common/Button.jsx'

export default function DocumentTable({ documents, onOpen, onDelete }) {
  return (
    <ul className="doclist">
      {documents.map((doc) => (
        <li key={doc.document_id} className="doc">
          <button type="button" className="doc__main" onClick={() => onOpen(doc)}>
            <span className="doc__icon" aria-hidden="true">
              <FileText size={18} />
            </span>
            <span className="doc__text">
              <span className="doc__name">{doc.filename}</span>
              <span className="doc__meta">
                {scopeLabel(doc.knowledge_scope)}, {plural(doc.chunk_count, 'passage')}
                {doc.page_count ? `, ${plural(doc.page_count, 'page')}` : ''}, {formatBytes(doc.file_size_bytes)}
              </span>
            </span>
            <span className="doc__side">
              <Badge tone="neutral">{doc.file_type.toUpperCase()}</Badge>
              <span className="doc__time">{formatRelativeTime(doc.uploaded_at)}</span>
            </span>
          </button>
          <IconButton icon={Trash2} label={`Delete ${doc.filename}`} className="doc__delete" onClick={() => onDelete(doc)} />
        </li>
      ))}
    </ul>
  )
}
