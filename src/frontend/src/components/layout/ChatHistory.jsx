import { Check, Pencil, Search, Trash2, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { NavLink, useMatch, useNavigate } from 'react-router-dom'

import { conversationsApi } from '../../api/index.js'
import { useConversations } from '../../context/ConversationsContext.jsx'
import { useToast } from '../../context/ToastContext.jsx'
import { historyErrorText } from '../../utils/history.js'
import { IconButton } from '../common/Button.jsx'
import { ConfirmDialog } from '../common/Modal.jsx'
import Skeleton from '../common/Skeleton.jsx'

/** One row: open, rename in place, delete (after confirming). Pure rendering plus the callbacks it is given. */
export function HistoryRow({ conversation, active, editing, onEdit, onRename, onCancel, onDelete }) {
  const [text, setText] = useState(conversation.title)
  if (editing) {
    return (
      <li className="history__item history__item--editing">
        <form
          className="history__rename"
          onSubmit={(event) => {
            event.preventDefault()
            onRename(text)
          }}
        >
          <input
            className="history__input"
            value={text}
            maxLength={120}
            autoFocus
            aria-label="Chat name"
            onChange={(event) => setText(event.target.value)}
            onKeyDown={(event) => event.key === 'Escape' && onCancel()}
          />
          <IconButton icon={Check} size="sm" label="Save name" type="submit" disabled={!text.trim()} />
          <IconButton icon={X} size="sm" label="Cancel rename" onClick={onCancel} />
        </form>
      </li>
    )
  }
  return (
    <li className={`history__item ${active ? 'history__item--active' : ''}`}>
      <NavLink to={`/c/${conversation.id}`} className="history__link" title={conversation.title}>
        {conversation.title}
      </NavLink>
      <IconButton icon={Pencil} size="sm" label={`Rename chat: ${conversation.title}`} className="history__act" onClick={onEdit} />
      <IconButton icon={Trash2} size="sm" label={`Delete chat: ${conversation.title}`} className="history__act history__delete" onClick={onDelete} />
    </li>
  )
}

/** The list body for each state. `state` is 'loading' | 'error' | 'empty' | 'no-match' | 'list'. */
export function HistoryBody({ state, error, query, onRetry, children }) {
  if (state === 'loading') {
    return (
      <div className="history__loading" role="status" aria-label="Loading chats">
        <Skeleton height={26} />
        <Skeleton height={26} />
        <Skeleton height={26} />
      </div>
    )
  }
  if (state === 'error') {
    return (
      <div className="history__error" role="alert">
        <p>{error}</p>
        <button type="button" className="history__retry" onClick={onRetry}>Try again</button>
      </div>
    )
  }
  if (state === 'empty') return <p className="history__empty">No chats yet. Ask a question and it is saved here, ready to reopen later.</p>
  if (state === 'no-match') return <p className="history__empty">No chats match “{query}”.</p>
  return <ul className="history__list">{children}</ul>
}

export default function ChatHistory() {
  const { conversations, status, error, reload, rename, remove } = useConversations()
  const toast = useToast()
  const navigate = useNavigate()
  const activeId = useMatch('/c/:conversationId')?.params.conversationId
  const [query, setQuery] = useState('')
  const [found, setFound] = useState({ status: 'idle', items: [], error: null })
  const [editing, setEditing] = useState(null)
  const [pendingDelete, setPendingDelete] = useState(null)
  const [deleting, setDeleting] = useState(false)
  const searchSeq = useRef(0)
  const term = query.trim()

  // Search runs on the server (titles and messages), after a short pause in typing.
  useEffect(() => {
    if (!term) return undefined
    const controller = new AbortController()
    const seq = ++searchSeq.current
    setFound((current) => ({ ...current, status: 'loading' }))
    const timer = setTimeout(async () => {
      try {
        const { items } = await conversationsApi.list({ q: term, signal: controller.signal })
        if (seq === searchSeq.current) setFound({ status: 'ready', items, error: null })
      } catch (failure) {
        if (seq === searchSeq.current && failure?.kind !== 'aborted') setFound({ status: 'error', items: [], error: historyErrorText(failure, 'Search failed.') })
      }
    }, 250)
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [term])

  const searching = term.length > 0
  const shown = searching ? found.items : conversations.filter((item) => item.messages.length > 0 || item.messageCount > 0)
  let state = 'list'
  if (searching) {
    if (found.status === 'loading' || found.status === 'idle') state = 'loading'
    else if (found.status === 'error') state = 'error'
    else if (shown.length === 0) state = 'no-match'
  } else if (status === 'loading' && conversations.length === 0) state = 'loading'
  else if (status === 'error' && conversations.length === 0) state = 'error'
  else if (shown.length === 0) state = 'empty'

  async function saveName(conversation, title) {
    const clean = title.trim()
    if (!clean || clean === conversation.title) return setEditing(null)
    try {
      await rename(conversation.id, clean)
      setFound((current) => ({ ...current, items: current.items.map((item) => (item.id === conversation.id ? { ...item, title: clean } : item)) }))
      setEditing(null)
      toast.success('Chat renamed.')
    } catch (failure) {
      toast.error(historyErrorText(failure, 'The chat could not be renamed.'))
    }
  }

  async function confirmDelete() {
    setDeleting(true)
    try {
      await remove(pendingDelete.id)
      setFound((current) => ({ ...current, items: current.items.filter((item) => item.id !== pendingDelete.id) }))
      if (pendingDelete.id === activeId) navigate('/chat')
      toast.success('Chat deleted.')
      setPendingDelete(null)
    } catch (failure) {
      toast.error(historyErrorText(failure, 'The chat could not be deleted.'))
    } finally {
      setDeleting(false)
    }
  }

  return (
    <div className="history" aria-label="Chat history">
      <p className="nav__title">Recent chats</p>
      <label className="history__search">
        <Search size={13} aria-hidden="true" />
        <input
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Search chats"
          aria-label="Search chats"
          maxLength={100}
        />
      </label>
      <HistoryBody state={state} error={searching ? found.error : historyErrorText(error, 'Your chats could not be loaded.')} query={term} onRetry={searching ? () => setQuery((value) => `${value}`) : () => reload()}>
        {shown.map((conversation) => (
          <HistoryRow
            key={conversation.id}
            conversation={conversation}
            active={conversation.id === activeId}
            editing={editing === conversation.id}
            onEdit={() => setEditing(conversation.id)}
            onCancel={() => setEditing(null)}
            onRename={(title) => saveName(conversation, title)}
            onDelete={() => setPendingDelete(conversation)}
          />
        ))}
      </HistoryBody>
      {pendingDelete ? (
        <ConfirmDialog
          title="Delete this chat?"
          confirmLabel="Delete chat"
          busy={deleting}
          onCancel={() => setPendingDelete(null)}
          onConfirm={confirmDelete}
        >
          “{pendingDelete.title}” and all of its questions and answers will be deleted from your account. This cannot be undone.
        </ConfirmDialog>
      ) : null}
    </div>
  )
}
