import { ChevronDown, Copy, ExternalLink, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'

import { formatDateTime, plural } from '../../utils/format.js'
import { purposeLabel } from '../../config/roles.js'
import SourceCard from '../chat/SourceCard.jsx'
import Button from '../common/Button.jsx'

/** One saved answer: the question, the answer as it was written, and the passages it cited. */
export default function SavedCard({ item, conversation, onRemove, onCopy }) {
  const [open, setOpen] = useState(false)
  const [openKeys, setOpenKeys] = useState(() => new Set())
  const listId = `saved-sources-${item.traceId}`

  function toggleSource(key) {
    setOpenKeys((current) => {
      const next = new Set(current)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  }

  return (
    <article className="saved">
      <header className="saved__head">
        <h3 className="saved__question">{item.question || 'Untitled question'}</h3>
        <p className="saved__meta">
          Saved {formatDateTime(item.savedAt)}
          {item.purpose ? <> · {purposeLabel(item.purpose)}</> : null}
          {item.model ? <> · <span className="mono">{item.model}</span></> : null}
        </p>
      </header>

      <p className="saved__answer">{item.answer}</p>

      <div className="saved__actions">
        <Button size="sm" icon={Copy} onClick={() => onCopy(item)}>
          Copy answer
        </Button>
        {conversation ? (
          <Link className="btn btn--sm" to={`/c/${conversation.id}`}>
            <ExternalLink size={14} aria-hidden="true" />
            Open conversation
          </Link>
        ) : (
          <span className="saved__gone" title="Conversations live only in the tab where they were created.">
            Original conversation is no longer open. This saved copy is complete.
          </span>
        )}
        <Button size="sm" variant="ghost" icon={Trash2} onClick={() => onRemove(item)} className="saved__remove">
          Remove
        </Button>
      </div>

      {item.citations.length > 0 ? (
        <div className="saved__sources">
          <button type="button" className="saved__toggle" aria-expanded={open} aria-controls={listId} onClick={() => setOpen((v) => !v)}>
            <ChevronDown size={15} aria-hidden="true" className={open ? 'saved__chev saved__chev--open' : 'saved__chev'} />
            {plural(item.citations.length, 'cited source')}
          </button>
          {open ? (
            <div id={listId} className="saved__list">
              {item.citations.map((source, index) => (
                <SourceCard
                  key={source.key}
                  source={source}
                  rank={index + 1}
                  expanded={openKeys.has(source.key)}
                  onToggle={() => toggleSource(source.key)}
                  focused={false}
                />
              ))}
            </div>
          ) : null}
        </div>
      ) : (
        <p className="saved__none">No citations were stored with this answer.</p>
      )}
    </article>
  )
}
