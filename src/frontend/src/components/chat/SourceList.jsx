import { FileText } from 'lucide-react'

import { plural } from '../../utils/format.js'
import RelevanceMeter from './RelevanceMeter.jsx'
import { pageLabel } from './SourceCard.jsx'

const INLINE_LIMIT = 3

/** Compact list under an assistant message. Clicking a row opens it in the source panel. */
export default function SourceList({ sources, onOpen, activeKey, panelOpen, label = 'source', caption = null }) {
  const shown = sources.slice(0, INLINE_LIMIT)
  const hidden = sources.length - shown.length

  return (
    <section className="sources" aria-label="Sources">
      <h3 className="sources__title">{plural(sources.length, label)}</h3>
      {caption ? <p className="sources__caption">{caption}</p> : null}
      <ul className="sources__list">
        {shown.map((source, index) => {
          const page = pageLabel(source)
          return (
            <li key={source.key}>
              <button
                type="button"
                className={`source-row ${panelOpen && activeKey === source.key ? 'source-row--active' : ''}`}
                onClick={() => onOpen(source.key)}
              >
                <span className="source-row__rank" aria-hidden="true">
                  {index + 1}
                </span>
                <FileText size={14} aria-hidden="true" className="source-row__icon" />
                <span className="source-row__name">{source.filename ?? 'Unnamed document'}</span>
                {page ? <span className="tab">{page}</span> : null}
                <RelevanceMeter score={source.score} compact />
              </button>
            </li>
          )
        })}
      </ul>
      {hidden > 0 ? (
        <button type="button" className="sources__more" onClick={() => onOpen(sources[INLINE_LIMIT].key)}>
          Show all {sources.length} sources
        </button>
      ) : null}
    </section>
  )
}
