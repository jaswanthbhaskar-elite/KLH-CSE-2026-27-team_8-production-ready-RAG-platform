import { ArrowRight, ArrowUpRight, Bookmark, Library, MessageSquarePlus, MessageSquareText } from 'lucide-react'
import { Link } from 'react-router-dom'

import { groupByDay } from '../../utils/home.js'
import { formatRelativeTime } from '../../utils/format.js'
import { COLLECTION_ICON, hueClass } from '../common/collectionIcons.js'
import Skeleton from '../common/Skeleton.jsx'

const ACTIVITY_ICON = { chat: MessageSquareText, saved: Bookmark }
const ACTIVITY_LABEL = { chat: 'Chat', saved: 'Saved answer' }

function longDate(now) {
  try {
    return now.toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long' })
  } catch {
    return ''
  }
}

/** Three ways in, set as a line of text links under the console. This is navigation, so it is not three cards. */
export function QuickActions({ savedCount }) {
  const rows = [
    { to: '/chat', icon: MessageSquarePlus, title: 'Start a conversation' },
    { to: '/library', icon: Library, title: 'Browse the library' },
    { to: '/saved', icon: Bookmark, title: 'Saved answers', text: typeof savedCount === 'number' ? `${savedCount} kept for later` : 'Kept for later' },
  ]
  return (
    <nav className="front__links" aria-label="Jump in">
      {rows.map(({ to, icon: Icon, title, text }) => (
        <Link key={to} to={to} className="front__link">
          <Icon size={15} aria-hidden="true" />
          <span>{title}</span>
          {text ? <span className="front__link-note">{text}</span> : null}
          <ArrowRight size={14} aria-hidden="true" className="front__link-go" />
        </Link>
      ))}
    </nav>
  )
}

/**
 * The collections this role may search, set as a ledger (a table of contents) rather than a grid of cards.
 * `counts` (documents per collection) is only known to administrators.
 */
export function CollectionCards({ collections, counts, onAsk }) {
  return (
    <section className="ledger" aria-labelledby="home-collections">
      <div className="section-head">
        <h2 className="section-title" id="home-collections">Your collections</h2>
        <Link to="/library" className="section-link">Open library <ArrowUpRight size={14} aria-hidden="true" /></Link>
      </div>
      <ul className="ledger__list">
        {collections.map((scope) => {
          const Icon = COLLECTION_ICON[scope.id] ?? Library
          return (
            <li key={scope.id} className={`ledger__row ${hueClass(scope.id)}`}>
              <span className="ledger__mark"><Icon size={20} aria-hidden="true" /></span>
              <div className="ledger__text">
                <h3 className="ledger__name">{scope.label}</h3>
                <p className="ledger__hint">{scope.hint}</p>
                <span className="ledger__id">{scope.id}</span>
              </div>
              {counts ? (
                <span className="ledger__count">
                  <strong>{counts[scope.id]}</strong>
                  <span>{counts[scope.id] === 1 ? 'document' : 'documents'}</span>
                </span>
              ) : null}
              <button type="button" className="ledger__ask" onClick={() => onAsk(scope.id)} aria-label={`Ask ${scope.label}`}>
                Ask this collection <ArrowRight size={14} aria-hidden="true" />
              </button>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

/** Real figures only. `value` null means still loading; a source that failed is left out by the caller, never shown as zero. */
export function StatTiles({ tiles }) {
  return (
    <section className="figures" aria-labelledby="home-stats">
      <h2 className="figures__title" id="home-stats">Your usage</h2>
      <dl className="figures__row">
        {tiles.map((tile) => (
          <div key={tile.label} className="figure">
            <dd className="figure__value">{tile.value === null ? <Skeleton width={36} height={30} /> : tile.value}</dd>
            <dt className="figure__label">{tile.label}</dt>
            {tile.hint ? <p className="figure__hint">{tile.hint}</p> : null}
          </div>
        ))}
      </dl>
    </section>
  )
}

/** Recent chats (this tab) and saved answers as a timeline, grouped by day. */
export function ActivityList({ items, status }) {
  const groups = groupByDay(items)
  return (
    <section className="timeline" aria-labelledby="home-activity">
      <h2 className="section-title" id="home-activity">Recent activity</h2>
      {status === 'loading' && items.length === 0 ? (
        <div className="activity-skeleton" role="status" aria-label="Loading recent activity">
          <Skeleton height={36} />
          <Skeleton height={36} />
        </div>
      ) : items.length === 0 ? (
        <p className="home__empty">Nothing yet. Ask a question and your chats and saved answers will show up here.</p>
      ) : (
        <div className="timeline__groups">
          {groups.map((group) => (
            <div key={group.label} className="timeline__group">
              <h3 className="timeline__day">{group.label}</h3>
              <ol className="timeline__list">
                {group.items.map((item) => {
                  const Icon = ACTIVITY_ICON[item.kind]
                  return (
                    <li key={`${item.kind}-${item.id}`} className={`timeline__item timeline__item--${item.kind}`}>
                      <span className="timeline__node" aria-hidden="true"><Icon size={12} /></span>
                      <Link to={item.to} className="timeline__link">
                        <span className="timeline__title">{item.title}</span>
                        <span className="timeline__meta">
                          <span>{ACTIVITY_LABEL[item.kind]}</span>
                          <span title={item.at}>{formatRelativeTime(item.at)}</span>
                        </span>
                      </Link>
                    </li>
                  )
                })}
              </ol>
            </div>
          ))}
        </div>
      )}
      <p className="home__note">Chats and saved answers are kept with your account. Only you can see them.</p>
    </section>
  )
}

/** The whole front page for given data. Pure rendering, so it can be tested in every state. */
export default function HomeBody({ greeting, name, summary, askSlot, savedCount, collections, counts, onAskCollection, tiles, activity, activityStatus }) {
  return (
    <div className="page">
      <div className="front">
        <header className="front__hero">
          <p className="front__kicker">{longDate(new Date())}</p>
          <h2 className="front__greeting">{name ? `${greeting}, ${name}` : greeting}</h2>
          <p className="front__prompt">What do you need to find out?</p>
          <div className="front__console">{askSlot}</div>
          <p className="front__lead">{summary}</p>
          <QuickActions savedCount={savedCount} />
        </header>

        {tiles.length > 0 ? <StatTiles tiles={tiles} /> : null}

        <div className="front__body">
          <CollectionCards collections={collections} counts={counts} onAsk={onAskCollection} />
          <ActivityList items={activity} status={activityStatus} />
        </div>
      </div>
    </div>
  )
}
