import { CircleAlert, RefreshCw } from 'lucide-react'

import { sectionStatus } from '../../utils/analytics.js'
import Button from '../common/Button.jsx'
import Skeleton from '../common/Skeleton.jsx'

/** A titled card. Shows a loading skeleton, an error with retry, or its children. */
export function Panel({ title, note, entry, onRetry, children, wide = false, className = '' }) {
  const state = sectionStatus(entry)
  return (
    <section className={`panel-card ${wide ? 'panel-card--wide' : ''} ${className}`} aria-busy={state === 'loading'}>
      <header className="panel-card__head">
        <h3 className="panel-card__title">{title}</h3>
        {note ? <p className="panel-card__note">{note}</p> : null}
      </header>
      {state === 'loading' ? (
        <div className="panel-card__loading" role="status" aria-label={`Loading ${title}`}>
          <Skeleton height={14} />
          <Skeleton height={14} width="82%" />
          <Skeleton height={14} width="64%" />
        </div>
      ) : null}
      {state === 'error' ? (
        <div className="panel-card__error" role="alert">
          <CircleAlert size={16} aria-hidden="true" />
          <p>{entry.error?.message ?? 'This section could not be loaded.'}</p>
          <Button size="sm" icon={RefreshCw} onClick={onRetry}>
            Try again
          </Button>
        </div>
      ) : null}
      {state === 'ready' ? children : null}
    </section>
  )
}

/** One headline number. `value` null shows the reason instead of a number, so unavailable is never shown as zero. */
export function Stat({ label, value, hint, tone, unavailable }) {
  return (
    <div className={`stat ${tone ? `stat--${tone}` : ''}`}>
      <dt className="stat__label">{label}</dt>
      <dd className="stat__value">
        {unavailable ? <span className="stat__na">Unavailable</span> : value}
      </dd>
      {unavailable ? <p className="stat__hint">{unavailable}</p> : hint ? <p className="stat__hint">{hint}</p> : null}
    </div>
  )
}
