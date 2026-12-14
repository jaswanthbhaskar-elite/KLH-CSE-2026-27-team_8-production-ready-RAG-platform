import { FileSearch, Trash2 } from 'lucide-react'
import { Link } from 'react-router-dom'

import { formatRelativeTime, plural } from '../../utils/format.js'
import { scopeLabel } from '../../utils/investigation.js'
import { IconButton } from '../common/Button.jsx'
import Skeleton from '../common/Skeleton.jsx'

/** Saved reports: loading, error, empty and list states. `state`: 'loading' | 'error' | 'empty' | 'list'. */
export default function SavedReports({ state, error, items, activeId, onDelete, onRetry }) {
  if (state === 'loading') {
    return (
      <div role="status" aria-label="Loading saved investigations" className="inv-saved__loading">
        <Skeleton height={54} /><Skeleton height={54} />
      </div>
    )
  }
  if (state === 'error') {
    return (
      <div role="alert" className="inv-saved__error">
        <p>{error}</p>
        <button type="button" className="history__retry" onClick={onRetry}>Try again</button>
      </div>
    )
  }
  if (state === 'empty') return <p className="inv-none">No saved reports yet. Run an investigation and choose Save report to keep it here.</p>
  return (
    <ul className="inv-saved__list">
      {items.map((item) => (
        <li key={item.id} className={`inv-saved__item ${item.id === activeId ? 'inv-saved__item--on' : ''}`}>
          <Link to={`/investigations/${item.id}`} className="inv-saved__link" aria-current={item.id === activeId ? 'page' : undefined}>
            <FileSearch size={14} aria-hidden="true" />
            <span className="inv-saved__title">{item.title}</span>
            <span className="inv-saved__meta">{plural(item.counts.findings ?? 0, 'finding')}{item.roundCount ? ` · ${plural(item.roundCount, 'follow-up')}` : ''} · {item.scopes.map(scopeLabel).join(', ')} · {formatRelativeTime(item.updatedAt)}</span>
          </Link>
          <IconButton icon={Trash2} size="sm" label={`Delete report: ${item.title}`} onClick={() => onDelete(item)} />
        </li>
      ))}
    </ul>
  )
}
