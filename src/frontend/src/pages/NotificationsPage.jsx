import { Bell, CheckCheck, RefreshCw } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useOutletContext } from 'react-router-dom'

import { alertsApi } from '../api/index.js'
import Badge from '../components/common/Badge.jsx'
import Banner from '../components/common/Banner.jsx'
import Button from '../components/common/Button.jsx'
import EmptyState from '../components/common/EmptyState.jsx'
import Skeleton from '../components/common/Skeleton.jsx'
import TopBar from '../components/layout/TopBar.jsx'
import { useToast } from '../context/ToastContext.jsx'
import { announceNotificationChange } from '../hooks/useUnreadCount.js'
import { STATUS_FILTERS, categoryMeta, priorityMeta } from '../utils/alerts.js'
import { formatDateTime, formatRelativeTime } from '../utils/format.js'

export function NotificationCard({ item, onRead, busy }) {
  const category = categoryMeta(item.category)
  const priority = priorityMeta(item.priority)
  return (
    <li className={`note ${item.read ? 'note--read' : 'note--unread'} note--${item.priority}`}>
      <div className="note__head">
        <Badge tone={category.tone}>{category.label}</Badge>
        <Badge tone={priority.tone}>{priority.label} priority</Badge>
        {!item.read ? <span className="note__dot" role="img" aria-label="Unread" /> : null}
      </div>
      <h3 className="note__title">{item.title}</h3>
      <p className="note__message">{item.message}</p>
      <div className="note__foot">
        <span className="note__meta">
          From {item.sender || 'KLH Administration'} · <time dateTime={item.createdAt ?? undefined} title={formatDateTime(item.createdAt)}>{formatRelativeTime(item.createdAt)}</time>
        </span>
        {!item.read ? <Button size="sm" icon={CheckCheck} disabled={busy} onClick={() => onRead(item)}>Mark as read</Button> : <span className="note__meta">Read</span>}
      </div>
    </li>
  )
}

/** The inbox for given data and state. Pure rendering, so loading, error, empty and ready can be tested. */
export function NotificationsBody({ status, data, filter, error, onFilter, onRetry, onRead, onReadAll, busyId }) {
  const unread = data?.unread ?? 0
  return (
    <>
      <div className="note-bar">
        <div role="tablist" aria-label="Filter notifications" className="tabs">
          {STATUS_FILTERS.map((f) => (
            <button key={f.id} type="button" role="tab" aria-selected={filter === f.id} className={`tabs__tab ${filter === f.id ? 'tabs__tab--active' : ''}`} onClick={() => onFilter(f.id)}>
              {f.label}
              {f.id === 'unread' && unread > 0 ? <span className="tabs__count tabs__count--alert">{unread}</span> : null}
            </button>
          ))}
        </div>
        <Button size="sm" icon={CheckCheck} disabled={unread === 0} onClick={onReadAll}>Mark all as read</Button>
      </div>

      {status === 'loading' ? <div className="note-skeleton" role="status" aria-label="Loading notifications"><Skeleton height={110} /><Skeleton height={110} /></div> : null}
      {status === 'error' ? (
        <Banner tone="danger" role="alert" actions={<Button size="sm" onClick={onRetry}>Try again</Button>}>{error?.message ?? 'Your notifications could not be loaded.'}</Banner>
      ) : null}
      {status === 'ready' && data && !data.linked ? (
        <EmptyState icon={Bell} title="No student record is linked to your account">
          Academic alerts are sent to the student record linked to your account. Ask an administrator to link yours.
        </EmptyState>
      ) : null}
      {status === 'ready' && data?.linked && data.notifications.length === 0 ? (
        <EmptyState icon={Bell} title={filter === 'unread' ? 'You are all caught up' : filter === 'read' ? 'No read notifications yet' : 'No notifications yet'}>
          {filter === 'unread' ? 'There is nothing unread.' : 'Alerts from your department will appear here.'}
        </EmptyState>
      ) : null}
      {status === 'ready' && data?.notifications.length > 0 ? (
        <ul className="note-list" aria-label="Notifications">
          {data.notifications.map((item) => <NotificationCard key={item.id} item={item} onRead={onRead} busy={busyId === item.id} />)}
        </ul>
      ) : null}
    </>
  )
}

export default function NotificationsPage() {
  const { openNav } = useOutletContext()
  const toast = useToast()
  const [filter, setFilter] = useState('all')
  const [state, setState] = useState({ status: 'loading', data: null, error: null })
  const [busyId, setBusyId] = useState(null)
  const controller = useRef(null)

  const load = useCallback(async (status, { quiet = false } = {}) => {
    controller.current?.abort()
    const current = new AbortController()
    controller.current = current
    if (!quiet) setState((s) => ({ ...s, status: 'loading', error: null }))
    try {
      const data = await alertsApi.mine({ status, signal: current.signal })
      setState({ status: 'ready', data, error: null })
    } catch (error) {
      if (!current.signal.aborted) setState((s) => ({ ...s, status: 'error', error }))
    }
  }, [])

  useEffect(() => {
    load(filter)
    return () => controller.current?.abort()
  }, [filter, load])

  async function read(item) {
    setBusyId(item.id)
    try {
      await alertsApi.markRead({ id: item.id })
      announceNotificationChange()
      await load(filter, { quiet: true })
    } catch (error) {
      toast.error(error?.message ?? 'It could not be marked as read.')
    } finally {
      setBusyId(null)
    }
  }

  async function readAll() {
    try {
      await alertsApi.markAllRead()
      announceNotificationChange()
      toast.success('All notifications marked as read.')
      await load(filter, { quiet: true })
    } catch (error) {
      toast.error(error?.message ?? 'They could not be marked as read.')
    }
  }

  return (
    <>
      <TopBar onMenu={openNav} title="Notifications" subtitle="Academic alerts for your account">
        <Button size="sm" icon={RefreshCw} onClick={() => load(filter)}>Refresh</Button>
      </TopBar>
      <div className="page">
        <div className="page__inner note-page">
          <NotificationsBody {...state} filter={filter} onFilter={setFilter} onRetry={() => load(filter)} onRead={read} onReadAll={readAll} busyId={busyId} />
        </div>
      </div>
    </>
  )
}
