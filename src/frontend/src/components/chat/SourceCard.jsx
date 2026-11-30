import { ChevronDown, FileText } from 'lucide-react'
import { useEffect, useRef } from 'react'

import CopyButton from '../common/CopyButton.jsx'
import RelevanceMeter from './RelevanceMeter.jsx'

export function pageLabel(source) {
  return source.pageNumber === null ? null : `p. ${source.pageNumber}`
}

/** One retrieved passage. Click to expand. Everything shown is what the backend sent. */
export default function SourceCard({ source, rank, expanded, onToggle, focused }) {
  const ref = useRef(null)

  useEffect(() => {
    if (focused) ref.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [focused])

  const page = pageLabel(source)
  const bodyId = `source-${source.key}`

  return (
    <article ref={ref} className={`source-card ${expanded ? 'source-card--open' : ''} ${focused ? 'source-card--focus' : ''}`}>
      <button type="button" className="source-card__head" onClick={onToggle} aria-expanded={expanded} aria-controls={bodyId}>
        <span className="source-card__rank" aria-hidden="true">
          {rank}
        </span>
        <span className="source-card__title">
          <span className="source-card__name">
            <FileText size={14} aria-hidden="true" />
            <span className="source-card__filename">{source.filename ?? 'Unnamed document'}</span>
            {page ? <span className="tab">{page}</span> : null}
          </span>
          <RelevanceMeter score={source.score} />
        </span>
        <ChevronDown size={16} className="source-card__chevron" aria-hidden="true" />
      </button>

      <div id={bodyId} className="source-card__body">
        <p className={`source-card__excerpt ${expanded ? '' : 'source-card__excerpt--clamp'}`}>
          {source.excerpt || 'No excerpt was returned for this source.'}
        </p>
        {expanded ? (
          <dl className="source-card__meta">
            <div>
              <dt>Passage</dt>
              <dd>
                <CopyButton value={source.chunkId ?? ''} label={source.chunkId ?? 'unknown'} title="Copy passage ID" />
              </dd>
            </div>
            <div>
              <dt>Document</dt>
              <dd>
                <CopyButton value={source.documentId ?? ''} label={source.documentId ?? 'unknown'} title="Copy document ID" />
              </dd>
            </div>
          </dl>
        ) : null}
      </div>
    </article>
  )
}
