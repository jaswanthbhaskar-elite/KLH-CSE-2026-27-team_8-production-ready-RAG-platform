import { FileText } from 'lucide-react'

import { plural } from '../../utils/format.js'
import RelevanceMeter from './RelevanceMeter.jsx'
import { pageLabel } from './SourceCard.jsx'

const INLINE_LIMIT = 4
const SNIPPET = 150

export function snippet(text, limit = SNIPPET) {
  const clean = String(text ?? '').replace(/\s+/g, ' ').trim()
  if (!clean) return ''
  return clean.length <= limit ? clean : `${clean.slice(0, limit).trimEnd()}...`
}

/**
 * The evidence trail beside an answer: the passages the backend returned, in rank order, joined by a line so they
 * read as part of the answer's reasoning path. Each shows its number (the same one the Sources panel uses), file,
 * page, similarity score and the opening words of the passage. Clicking one opens the full passage.
 */
export default function SourceList({ sources, onOpen, activeKey, panelOpen, label = 'source', caption = null }) {
  const shown = sources.slice(0, INLINE_LIMIT)
  const hidden = sources.length - shown.length

  return (
    <aside className="evidence" aria-label="Sources">
      <header className="evidence__head">
        <h3 className="evidence__title">{plural(sources.length, label)}</h3>
      </header>
      {caption ? <p className="evidence__caption">{caption}</p> : null}
      <ol className="evidence__trail">
        {shown.map((source, index) => {
          const page = pageLabel(source)
          const text = snippet(source.excerpt)
          const active = panelOpen && activeKey === source.key
          return (
            <li key={source.key} className="evidence__item">
              <span className="evidence__node" aria-hidden="true">{index + 1}</span>
              <button
                type="button"
                className={`cite ${active ? 'cite--active' : ''}`}
                onClick={() => onOpen(source.key)}
                aria-label={`Source ${index + 1}: ${source.filename ?? 'Unnamed document'}${page ? `, ${page}` : ''}`}
              >
                <span className="cite__name">
                  <FileText size={13} aria-hidden="true" />
                  <span className="cite__file">{source.filename ?? 'Unnamed document'}</span>
                  {page ? <span className="tab">{page}</span> : null}
                </span>
                {text ? <span className="cite__text">{text}</span> : null}
                <RelevanceMeter score={source.score} compact />
              </button>
            </li>
          )
        })}
      </ol>
      {hidden > 0 ? (
        <button type="button" className="sources__more" onClick={() => onOpen(sources[INLINE_LIMIT].key)}>
          View all {sources.length}
        </button>
      ) : null}
    </aside>
  )
}
