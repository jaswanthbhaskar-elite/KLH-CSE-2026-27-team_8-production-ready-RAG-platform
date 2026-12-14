import { RefreshCw } from 'lucide-react'
import { useState } from 'react'
import { useOutletContext } from 'react-router-dom'

import { BarList, DailyChart, Donut, Spectrum } from '../components/analytics/Charts.jsx'
import { Panel, Stat } from '../components/analytics/Panels.jsx'
import Banner from '../components/common/Banner.jsx'
import Button from '../components/common/Button.jsx'
import TopBar from '../components/layout/TopBar.jsx'
import { scopeLabel } from '../config/roles.js'
import { useAnalytics } from '../hooks/useAnalytics.js'
import { OUTCOME_LABELS, RANGES, formatPercent, formatSince, hasAnyCollectedDay, lastDays, reasonLabel } from '../utils/analytics.js'
import { formatDateTime, formatRelativeTime } from '../utils/format.js'

export function collectionStart(sections) {
  for (const name of ['queries', 'feedback', 'usage']) {
    const since = sections[name]?.data?.collection_started_at
    if (since) return formatSince(since)
  }
  return null
}

function scopeName(scope) {
  return scope.startsWith('(') ? scope : scopeLabel(scope)
}

function KnowledgeSection({ entry, retry }) {
  const d = entry?.data
  return (
    <Panel title="Knowledge base" note="Live from the document library." entry={entry} onRetry={retry} wide>
      {d ? (
        <div className="knowledge">
          <dl className="stats">
            <Stat label="Documents" value={d.total_documents} />
            <Stat
              label="Indexed chunks"
              value={d.indexed_chunks?.available ? d.indexed_chunks.value : null}
              unavailable={d.indexed_chunks?.available ? null : d.indexed_chunks?.reason ?? 'Not available.'}
              hint="Stored passages. Search index freshness is on the Documents page."
            />
          </dl>
          <div>
            <h4 className="mini-title">Documents by scope</h4>
            <BarList items={d.documents_by_scope.map((s) => ({ label: scopeLabel(s.scope), value: s.documents }))} empty="No documents have been uploaded." />
            <h4 className="mini-title">Ingestion status</h4>
            {d.ingestion_status?.available ? (
              <BarList items={d.ingestion_status.counts.map((s) => ({ label: s.status, value: s.documents }))} tone="info" empty="No documents." />
            ) : (
              <p className="chart-empty">Not tracked.</p>
            )}
          </div>
          <div className="grid-2__full">
            <h4 className="mini-title">Recently uploaded</h4>
            {d.recent_documents.length === 0 ? (
              <p className="chart-empty">No documents yet.</p>
            ) : (
              <ul className="rows">
                {d.recent_documents.map((doc) => (
                  <li key={doc.document_id} className="rows__item">
                    <span className="rows__main">{doc.filename}</span>
                    <span className="rows__meta">{scopeLabel(doc.scope)} · {doc.chunks} chunks · {formatRelativeTime(doc.uploaded_at)}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      ) : null}
    </Panel>
  )
}

function QueriesSection({ entry, retry, range }) {
  const d = entry?.data
  const daily = d ? lastDays(d.daily, range) : []
  return (
    <Panel title="Query activity" note="Counts every question asked since collection began." entry={entry} onRetry={retry} wide className="panel--lead">
      {d ? (
        <>
          <div className="outcomes">
            <dl className="outcomes__total">
              <Stat label="Total queries" value={d.total_queries} />
            </dl>
            <Spectrum
              caption="No queries have been recorded yet."
              items={[
                { label: OUTCOME_LABELS.answered, value: d.answered, tone: 'answered' },
                { label: OUTCOME_LABELS.needs_review, value: d.needs_review, tone: 'review' },
                { label: OUTCOME_LABELS.refused, value: d.refused, tone: 'refused' },
              ]}
            />
          </div>
          <div className="report__daily">
            <h4 className="mini-title">Last {daily.length} days (UTC)</h4>
            {hasAnyCollectedDay(daily) ? <DailyChart daily={daily} height={150} /> : <p className="chart-empty">No days have been collected yet.</p>}
          </div>
          <div>
            <h4 className="mini-title">Why questions were not answered</h4>
            <BarList
              items={d.not_answered_by_reason.map((r) => ({ label: reasonLabel(r.reason), value: r.count, hint: r.reason }))}
              tone="warn"
              empty="Every recorded question was answered."
            />
          </div>
        </>
      ) : null}
    </Panel>
  )
}

function FeedbackSection({ entry, retry }) {
  const d = entry?.data
  return (
    <Panel title="User feedback" note="Ratings given to answers. No user is identified." entry={entry} onRetry={retry}>
      {d ? (
        <>
          <dl className="stats stats--3">
            <Stat label="Helpful" value={d.positive} tone="good" />
            <Stat label="Not helpful" value={d.negative} tone="bad" />
            <Stat
              label="Helpful share"
              value={d.positive_ratio.available ? formatPercent(d.positive_ratio.value) : null}
              unavailable={d.positive_ratio.available ? null : d.positive_ratio.reason}
            />
          </dl>
          <Donut
            centre={d.total}
            caption="No feedback has been given yet."
            items={[
              { label: 'Helpful', value: d.positive, tone: 'up' },
              { label: 'Not helpful', value: d.negative, tone: 'down' },
            ]}
          />
          <h4 className="mini-title">Recent feedback</h4>
          {d.recent.length === 0 ? (
            <p className="chart-empty">No feedback yet.</p>
          ) : (
            <ul className="rows">
              {d.recent.map((item, index) => (
                <li key={`${item.updated_at}-${index}`} className="rows__item">
                  <span className={`rating rating--${item.rating}`}>{item.rating === 'up' ? 'Helpful' : 'Not helpful'}</span>
                  <span className="rows__main">{item.comment ?? <em className="rows__none">No note</em>}</span>
                  <span className="rows__meta">{formatRelativeTime(item.updated_at)}</span>
                </li>
              ))}
            </ul>
          )}
          <p className="panel-card__foot">{d.recent_note}</p>
        </>
      ) : null}
    </Panel>
  )
}

function UsageSection({ entry, retry }) {
  const d = entry?.data
  return (
    <Panel title="Usage insights" note="Where questions go and which documents back the answers." entry={entry} onRetry={retry}>
      {d ? (
        <>
          <h4 className="mini-title">Most requested scopes</h4>
          <BarList items={d.top_scopes.map((s) => ({ label: scopeName(s.scope), value: s.queries }))} empty="No queries yet." />
          <p className="panel-card__foot">{d.top_scopes_note}</p>
          <h4 className="mini-title">Most cited documents</h4>
          <BarList items={d.top_documents.map((x) => ({ label: x.filename, value: x.times_cited, hint: x.scope ? scopeLabel(x.scope) : undefined }))} tone="info" empty="No answer has cited a document yet." />
          <p className="panel-card__foot">{d.top_documents_note}</p>
          <h4 className="mini-title">Recent activity</h4>
          {d.recent_activity.length === 0 ? (
            <p className="chart-empty">No activity yet.</p>
          ) : (
            <ul className="rows">
              {d.recent_activity.map((a, index) => (
                <li key={`${a.at}-${index}`} className="rows__item" title={formatDateTime(a.at)}>
                  <span className={`dot dot--${a.status}`} aria-hidden="true" />
                  <span className="rows__main">
                    {OUTCOME_LABELS[a.status] ?? a.status}
                    {a.reason ? ` · ${reasonLabel(a.reason)}` : ''}
                  </span>
                  <span className="rows__meta">{a.scopes.map(scopeName).join(', ')} · {formatRelativeTime(a.at)}</span>
                </li>
              ))}
            </ul>
          )}
        </>
      ) : null}
    </Panel>
  )
}

/** The page content for given section states. Pure rendering, so every state can be tested. */
export function AnalyticsBody({ sections, reload, range = 14, onRange = () => {} }) {
  const since = collectionStart(sections)
  return (
    <div className="page">
      <div className="report">
        <header className="report__head">
          <div>
            <h2 className="page__title">Platform analytics</h2>
            <p className="page__lead">Totals and trends from the platform’s own records. Questions, answers and people are never shown here.</p>
          </div>
          <div className="range" role="group" aria-label="Chart period">
            <span className="range__label">Chart period</span>
            {RANGES.map((item) => (
              <button key={item.days} type="button" className={`range__opt ${range === item.days ? 'range__opt--on' : ''}`} aria-pressed={range === item.days} onClick={() => onRange(item.days)}>
                {item.label}
              </button>
            ))}
          </div>
        </header>
        <Banner tone="info">
          {since ? <>Query and feedback figures count activity <strong>from {since}</strong>. Earlier activity was not recorded and is not estimated.</> : <>Query and feedback figures count only activity recorded since analytics collection began.</>}
          {' '}Totals and ratios always cover everything collected.
        </Banner>
        <QueriesSection entry={sections.queries} retry={reload} range={range} />
        <div className="report__split">
          <div className="report__col">
            <UsageSection entry={sections.usage} retry={reload} />
            <KnowledgeSection entry={sections.knowledge} retry={reload} />
          </div>
          <div className="report__col report__col--side">
            <FeedbackSection entry={sections.feedback} retry={reload} />
          </div>
        </div>
      </div>
    </div>
  )
}

export default function AnalyticsPage() {
  const { openNav } = useOutletContext()
  const { sections, reload } = useAnalytics()
  const [range, setRange] = useState(14)
  return (
    <>
      <TopBar onMenu={openNav} title="Analytics" subtitle="Platform activity from real records">
        <Button size="sm" icon={RefreshCw} onClick={reload}>Refresh</Button>
      </TopBar>
      <AnalyticsBody sections={sections} reload={reload} range={range} onRange={setRange} />
    </>
  )
}
