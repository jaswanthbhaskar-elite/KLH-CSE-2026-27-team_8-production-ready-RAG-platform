import { Bookmark, RefreshCw, Search } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link, useOutletContext } from 'react-router-dom'

import { answersApi } from '../api/index.js'
import Banner from '../components/common/Banner.jsx'
import Button from '../components/common/Button.jsx'
import EmptyState from '../components/common/EmptyState.jsx'
import { ConfirmDialog } from '../components/common/Modal.jsx'
import Skeleton from '../components/common/Skeleton.jsx'
import TopBar from '../components/layout/TopBar.jsx'
import SavedCard from '../components/saved/SavedCard.jsx'
import { useConversations } from '../context/ConversationsContext.jsx'
import { useToast } from '../context/ToastContext.jsx'
import { useSavedAnswers } from '../hooks/useSavedAnswers.js'
import { filterSaved, findConversationForTrace } from '../utils/answers.js'
import { formatRelativeTime, plural } from '../utils/format.js'

/** Two panes: an index of saved questions, and the selected answer open for reading with its sources. */
function SavedReader({ visible, conversations, onCopy, onRemove }) {
  const [selected, setSelected] = useState(null)
  const current = visible.find((item) => item.traceId === selected) ?? visible[0]
  return (
    <div className="reader">
      <ul className="reader__index" aria-label="Saved questions">
        {visible.map((item) => (
          <li key={item.traceId}>
            <button type="button" className={`reader__item ${item.traceId === current.traceId ? 'reader__item--on' : ''}`} aria-current={item.traceId === current.traceId ? 'true' : undefined} onClick={() => setSelected(item.traceId)}>
              <span className="reader__q">{item.question || 'Untitled question'}</span>
              <span className="reader__meta">
                <span>{formatRelativeTime(item.savedAt)}</span>
                {item.citations.length > 0 ? <span>{plural(item.citations.length, 'source')}</span> : null}
              </span>
            </button>
          </li>
        ))}
      </ul>
      <div className="reader__pane">
        <SavedCard key={current.traceId} item={current} conversation={findConversationForTrace(conversations, current.traceId)} onCopy={onCopy} onRemove={onRemove} />
      </div>
    </div>
  )
}

/** The list area for given data and state. Pure rendering, so loading, error, empty and ready can be tested. */
export function SavedBody({ status, items, visible, error, query, onQuery, onRetry, conversations, onCopy, onRemove }) {
  return (
    <>
          {status === 'ready' && items.length > 0 ? (
            <div className="saved-search">
              <Search size={15} aria-hidden="true" />
              <input
                type="search"
                value={query}
                onChange={(event) => onQuery(event.target.value)}
                placeholder="Search your saved answers"
                aria-label="Search saved answers"
              />
              <span className="saved-search__count">{plural(visible.length, 'answer')}</span>
            </div>
          ) : null}

          {status === 'loading' ? (
            <div className="saved-skeleton" role="status" aria-label="Loading saved answers">
              <Skeleton height={140} />
              <Skeleton height={140} />
            </div>
          ) : null}

          {status === 'error' ? (
            <Banner tone="danger" role="alert" actions={<Button size="sm" onClick={onRetry}>Try again</Button>}>
              {error?.message ?? 'Your saved answers could not be loaded.'}
            </Banner>
          ) : null}

          {status === 'ready' && items.length === 0 ? (
            <EmptyState
              icon={Bookmark}
              title="Nothing saved yet"
              actions={<Link className="btn btn--primary" to="/chat">Ask a question</Link>}
            >
              Use Save under an answer to keep it here, with its sources.
            </EmptyState>
          ) : null}

          {status === 'ready' && items.length > 0 && visible.length === 0 ? (
            <EmptyState icon={Search} title="No matches">No saved answer mentions “{query.trim()}”.</EmptyState>
          ) : null}

          {status === 'ready' && visible.length > 0 ? (
            <SavedReader visible={visible} conversations={conversations} onCopy={onCopy} onRemove={onRemove} />
          ) : null}
    </>
  )
}

export default function SavedPage() {
  const { openNav } = useOutletContext()
  const { status, items, error, reload, removeLocal } = useSavedAnswers()
  const { conversations } = useConversations()
  const toast = useToast()
  const [query, setQuery] = useState('')
  const [pending, setPending] = useState(null)
  const [removing, setRemoving] = useState(false)
  const [removeError, setRemoveError] = useState(null)

  const visible = useMemo(() => filterSaved(items, query), [items, query])

  async function copy(item) {
    try {
      await navigator.clipboard.writeText(item.answer)
      toast.success('Answer copied.')
    } catch {
      toast.error('Copying is blocked in this browser.')
    }
  }

  async function confirmRemove() {
    setRemoving(true)
    setRemoveError(null)
    try {
      await answersApi.unsave({ traceId: pending.traceId })
      removeLocal(pending.traceId)
      toast.success('Removed from saved answers.')
      setPending(null)
    } catch (err) {
      setRemoveError(err?.message ?? 'The answer could not be removed.')
    } finally {
      setRemoving(false)
    }
  }

  return (
    <>
      <TopBar onMenu={openNav} title="Saved answers" subtitle={status === 'ready' ? plural(items.length, 'answer') : 'Answers you kept'}>
        <Button size="sm" icon={RefreshCw} onClick={reload}>Refresh</Button>
      </TopBar>
      <div className="page">
        <div className="page__inner">
          <header className="page__head">
            <h2 className="page__title">Saved answers</h2>
            <p className="page__lead">Answers you kept, with the question and the passages they cited. Only you can see them, and they stay after you close the tab.</p>
          </header>

          <SavedBody
            status={status}
            items={items}
            visible={visible}
            error={error}
            query={query}
            onQuery={setQuery}
            onRetry={reload}
            conversations={conversations}
            onCopy={copy}
            onRemove={(it) => { setRemoveError(null); setPending(it) }}
          />
        </div>
      </div>

      {pending ? (
        <ConfirmDialog title="Remove this saved answer?" confirmLabel="Remove answer" busy={removing} onConfirm={confirmRemove} onCancel={() => setPending(null)}>
          “{pending.question}” will be removed from your saved answers. The conversation it came from is not affected.
          {removeError ? <span className="confirm__error" role="alert">{removeError}</span> : null}
        </ConfirmDialog>
      ) : null}
    </>
  )
}
