import { FileText, Files, Lock, Search, ShieldCheck } from 'lucide-react'
import { Link } from 'react-router-dom'

import { roleLabel, scopeLabel } from '../../config/roles.js'
import { SORTS, fileKind, fileKinds } from '../../utils/library.js'
import { formatBytes, formatRelativeTime, plural } from '../../utils/format.js'
import Badge from '../common/Badge.jsx'
import { ALL_COLLECTIONS_ICON, COLLECTION_ICON, hueClass } from '../common/collectionIcons.js'
import Banner from '../common/Banner.jsx'
import Button from '../common/Button.jsx'
import EmptyState from '../common/EmptyState.jsx'
import Skeleton from '../common/Skeleton.jsx'

export function Toolbar({ admin, query, onQuery, kind, onKind, kinds, sort, onSort, resultCount, noun }) {
  return (
    <div className="lib-toolbar">
      <label className="lib-search">
        <Search size={15} aria-hidden="true" />
        <input
          type="search"
          value={query}
          onChange={(event) => onQuery(event.target.value)}
          placeholder={admin ? 'Search documents by file name' : 'Search collections'}
          aria-label={admin ? 'Search documents' : 'Search collections'}
        />
      </label>
      {admin ? (
        <>
          <select className="select select--compact" value={kind} onChange={(event) => onKind(event.target.value)} aria-label="File type">
            <option value="all">All file types</option>
            {kinds.map((item) => (
              <option key={item} value={item}>{item}</option>
            ))}
          </select>
          <select className="select select--compact" value={sort} onChange={(event) => onSort(event.target.value)} aria-label="Sort documents">
            {SORTS.map((item) => (
              <option key={item.id} value={item.id}>{item.label}</option>
            ))}
          </select>
        </>
      ) : null}
      <span className="lib-toolbar__count" role="status">{plural(resultCount, noun)}</span>
    </div>
  )
}

/**
 * The collection index down the left of the library. Each collection has its own hue and icon. Administrators also see
 * how many documents it holds and its share of the whole library as a thin bar (real counts only).
 */
export function CollectionTabs({ collections, active, onChange, counts, total, locked = [] }) {
  const lockedIds = new Set(locked)
  return (
    <nav className="stacks" role="group" aria-label="Filter by collection">
      <button type="button" className={`stack stack--all ${active === 'all' ? 'stack--on' : ''}`} aria-pressed={active === 'all'} onClick={() => onChange('all')}>
        <span className="stack__mark"><ALL_COLLECTIONS_ICON size={17} aria-hidden="true" /></span>
        <span className="stack__label">All collections</span>
        {counts ? <span className="stack__n">{total}</span> : null}
      </button>
      {collections.map((scope) => {
        const Icon = COLLECTION_ICON[scope.id] ?? ALL_COLLECTIONS_ICON
        const n = counts ? counts[scope.id] ?? 0 : null
        return (
          <button
            key={scope.id}
            type="button"
            className={`stack ${hueClass(scope.id)} ${active === scope.id ? 'stack--on' : ''} ${lockedIds.has(scope.id) ? 'stack--locked' : ''}`}
            aria-pressed={active === scope.id}
            onClick={() => onChange(scope.id)}
          >
            <span className="stack__mark"><Icon size={17} aria-hidden="true" /></span>
            <span className="stack__label">{scope.label}</span>
            {counts ? <span className="stack__n">{n}</span> : null}
            {counts && total > 0 ? <span className="stack__share" aria-hidden="true"><i style={{ width: `${Math.round((n / total) * 100)}%` }} /></span> : null}
          </button>
        )
      })}
    </nav>
  )
}

/** One document as a row in the ledger. */
export function DocumentCard({ doc, onOpen }) {
  const kind = fileKind(doc)
  return (
    <li>
      <button type="button" className={`dlist__row ${hueClass(doc.knowledge_scope)}`} onClick={() => onOpen(doc)} aria-label={`Open details for ${doc.filename}`}>
        <span className={`dlist__type dlist__type--${kind.toLowerCase()}`} aria-hidden="true">
          <FileText size={16} />
          <span>{kind}</span>
        </span>
        <span className="dlist__main">
          <span className="dlist__name">{doc.filename}</span>
          <span className="dlist__meta">
            {plural(doc.chunk_count, 'passage')}
            {doc.page_count ? ` · ${plural(doc.page_count, 'page')}` : ''} · {formatBytes(doc.file_size_bytes)}
          </span>
        </span>
        <span className="dlist__scope">
          <i className="dlist__dot" aria-hidden="true" />
          {scopeLabel(doc.knowledge_scope)}
        </span>
        {doc.status && doc.status !== 'ready' && doc.status !== 'indexed' ? <Badge tone="warn">{doc.status}</Badge> : null}
        <span className="dlist__time" title={doc.uploaded_by ? `Uploaded by ${doc.uploaded_by}` : undefined}>{formatRelativeTime(doc.uploaded_at)}</span>
      </button>
    </li>
  )
}

/** Every collection, with a clear indicator of whether this role may search it. Set as dossiers, not cards. */
export function CollectionGrid({ role, scopes, allowed, counts, onAsk }) {
  const allowedIds = new Set(allowed.map((scope) => scope.id))
  return (
    <ul className="dossiers">
      {scopes.map((scope) => {
        const permitted = allowedIds.has(scope.id)
        const Icon = COLLECTION_ICON[scope.id] ?? ALL_COLLECTIONS_ICON
        return (
          <li key={scope.id} className={`dossier ${hueClass(scope.id)} ${permitted ? '' : 'dossier--locked lib-collection--locked'}`}>
            <span className="dossier__mark"><Icon size={22} aria-hidden="true" /></span>
            <div className="dossier__body">
              <div className="dossier__head">
                <h3 className="dossier__name">{scope.label}</h3>
                {permitted ? (
                  <Badge tone="success"><ShieldCheck size={12} aria-hidden="true" /> Available to you</Badge>
                ) : (
                  <Badge><Lock size={12} aria-hidden="true" /> Not available</Badge>
                )}
              </div>
              <p className="dossier__hint">{scope.hint}</p>
              <div className="dossier__foot">
                {permitted ? (
                  <>
                    <span className="dossier__count">{counts ? plural(counts[scope.id] ?? 0, 'document') : 'Searchable in chat'}</span>
                    <Button size="sm" onClick={() => onAsk(scope.id)}>Ask this collection</Button>
                  </>
                ) : (
                  <span className="dossier__count">Not part of the {roleLabel(role)} role</span>
                )}
              </div>
            </div>
          </li>
        )
      })}
    </ul>
  )
}

/** The Library for given data and state. Pure rendering, so loading, error, empty and ready can be tested. */
export default function LibraryBody({
  role, admin, collections, status, documents, visible, error, counts, query, onQuery, scope, onScope, kind, onKind, sort, onSort, onRetry, onAskCollection, onOpenDocument, visibleCollections,
}) {
  const active = scope === 'all' ? null : collections.find((item) => item.id === scope) ?? visibleCollections.find((item) => item.id === scope) ?? null
  const total = documents.length
  const lockedIds = admin ? [] : visibleCollections.filter((item) => !collections.some((c) => c.id === item.id)).map((item) => item.id)
  const shownCollections = scope === 'all' ? visibleCollections : visibleCollections.filter((item) => item.id === scope)
  return (
    <div className="page">
      <div className="shelf">
        <header className="shelf__head">
          <div>
            <h2 className="page__title">Library</h2>
            <p className="page__lead">
              {admin
                ? 'Every document in the knowledge base, by collection. Open one to see the passages it was split into.'
                : `The collections the ${roleLabel(role)} role can search. Answers always cite the exact file and page.`}
            </p>
          </div>
          {admin ? (
            <Link to="/documents" className="btn btn--primary page__cta"><Files size={16} aria-hidden="true" /> Manage documents</Link>
          ) : null}
        </header>

        {admin ? (
          <Toolbar admin query={query} onQuery={onQuery} kind={kind} onKind={onKind} kinds={fileKinds(documents)} sort={sort} onSort={onSort} resultCount={visible.length} noun="document" />
        ) : (
          <Toolbar admin={false} query={query} onQuery={onQuery} resultCount={visibleCollections.length} noun="collection" />
        )}

        <div className="shelf__grid">
          <CollectionTabs
            collections={admin ? collections : visibleCollections}
            active={scope}
            onChange={onScope}
            counts={admin && status === 'ready' ? counts : null}
            total={total}
            locked={lockedIds}
          />

          <section className="shelf__main" aria-label={active ? active.label : 'All collections'}>
            <div className={`shelf__title ${active ? hueClass(active.id) : ''}`}>
              <h3>{active ? active.label : 'All collections'}</h3>
              <p>{active ? active.hint : admin ? 'Every document you can manage.' : 'Everything the platform holds, with what your role may search.'}</p>
              {active && collections.some((item) => item.id === active.id) ? (
                <Button size="sm" onClick={() => onAskCollection(active.id)}>Ask this collection</Button>
              ) : null}
            </div>

            {admin ? (
              <>
                {status === 'loading' ? (
                  <div className="lib-skeleton" role="status" aria-label="Loading documents">
                    <Skeleton height={64} /><Skeleton height={64} /><Skeleton height={64} />
                  </div>
                ) : null}
                {status === 'error' ? (
                  <Banner tone="danger" role="alert" actions={<Button size="sm" onClick={onRetry}>Try again</Button>}>
                    {error?.message ?? 'The documents could not be loaded.'}
                  </Banner>
                ) : null}
                {status === 'ready' && documents.length === 0 ? (
                  <EmptyState icon={Files} title="No documents yet" actions={<Link className="btn btn--primary" to="/documents">Upload a document</Link>}>
                    The library is empty. Upload a PDF or TXT file to add the first one.
                  </EmptyState>
                ) : null}
                {status === 'ready' && documents.length > 0 && visible.length === 0 ? (
                  <EmptyState icon={Search} title="No matching documents">Try a different search, collection or file type.</EmptyState>
                ) : null}
                {status === 'ready' && visible.length > 0 ? (
                  <ul className="dlist">
                    {visible.map((doc) => (
                      <DocumentCard key={doc.document_id} doc={doc} onOpen={onOpenDocument} />
                    ))}
                  </ul>
                ) : null}
              </>
            ) : (
              <>
                <Banner tone="info">
                  Individual documents are listed for administrators only. You can search every collection marked available from chat, and each answer cites its source files.
                </Banner>
                {shownCollections.length === 0 ? (
                  <EmptyState icon={Search} title="No matching collections">No collection matches “{query.trim()}”.</EmptyState>
                ) : (
                  <CollectionGrid role={role} scopes={shownCollections} allowed={collections} counts={null} onAsk={onAskCollection} />
                )}
              </>
            )}
          </section>
        </div>
      </div>
    </div>
  )
}
