import { Check, RefreshCw, RotateCcw, ShieldOff, UserX, Users } from 'lucide-react'
import { useMemo, useState } from 'react'
import { useOutletContext } from 'react-router-dom'

import { adminApi } from '../api/index.js'
import Badge from '../components/common/Badge.jsx'
import Banner from '../components/common/Banner.jsx'
import Button from '../components/common/Button.jsx'
import EmptyState from '../components/common/EmptyState.jsx'
import { Modal } from '../components/common/Modal.jsx'
import Skeleton from '../components/common/Skeleton.jsx'
import TopBar from '../components/layout/TopBar.jsx'
import { roleLabel } from '../config/roles.js'
import { useToast } from '../context/ToastContext.jsx'
import { useUsers } from '../hooks/useUsers.js'
import { formatDateTime, formatRelativeTime, plural } from '../utils/format.js'

const TABS = [
  { id: 'pending', label: 'Pending' },
  { id: 'approved', label: 'Approved' },
  { id: 'rejected', label: 'Rejected' },
  { id: 'suspended', label: 'Suspended' },
]

const TONE = { pending: 'warn', approved: 'success', rejected: 'danger', suspended: 'danger' }

// Which actions the backend allows from each status (auth/service.py TRANSITIONS).
const ACTIONS = {
  pending: [
    { action: 'approve', label: 'Approve', icon: Check, variant: 'primary' },
    { action: 'reject', label: 'Reject', icon: UserX, needsReason: true },
  ],
  approved: [{ action: 'suspend', label: 'Suspend', icon: ShieldOff, needsReason: true }],
  rejected: [{ action: 'approve', label: 'Approve instead', icon: Check }],
  suspended: [{ action: 'reinstate', label: 'Reinstate', icon: RotateCcw, variant: 'primary' }],
}

const PAST = { approve: 'Approved', reject: 'Rejected', suspend: 'Suspended', reinstate: 'Reinstated' }

function ReasonDialog({ target, onCancel, onConfirm, busy, error }) {
  const [reason, setReason] = useState('')
  const verb = target.action.label.toLowerCase()
  return (
    <Modal title={`${target.action.label} ${target.user.full_name}?`} onClose={onCancel}>
      <p className="modal__body">
        {target.action.action === 'reject'
          ? 'They will not be able to sign in. The reason is shown to them.'
          : 'Their active sessions end immediately. The reason is shown to them.'}
      </p>
      <label className="form-field__label" htmlFor="decision-reason">
        Reason (optional)
      </label>
      <input
        id="decision-reason"
        className="form-field__input"
        value={reason}
        maxLength={200}
        onChange={(event) => setReason(event.target.value)}
        placeholder="For example: not a current KLH student"
        autoFocus
      />
      {error ? <Banner tone="danger" role="alert">{error}</Banner> : null}
      <div className="modal__actions">
        <Button onClick={onCancel} disabled={busy}>Cancel</Button>
        <Button variant="danger" onClick={() => onConfirm(reason.trim())} disabled={busy}>
          {busy ? 'Working' : `Yes, ${verb}`}
        </Button>
      </div>
    </Modal>
  )
}

function UserRow({ user, onAct, busyId }) {
  const actions = ACTIONS[user.status] ?? []
  const busy = busyId === user.user_id
  return (
    <li className="user">
      <div className="user__main">
        <span className="user__name">{user.full_name}</span>
        <span className="user__email">{user.email}</span>
        <span className="user__meta">
          {user.status === 'pending' ? 'Requested ' : 'Registered '}
          <time dateTime={user.created_at} title={formatDateTime(user.created_at)}>
            {formatRelativeTime(user.created_at)}
          </time>
          {user.status_reason ? ` with note: ${user.status_reason}` : ''}
        </span>
      </div>
      <div className="user__badges">
        <Badge tone="neutral">{roleLabel(user.role)}</Badge>
        <Badge tone={TONE[user.status]}>{user.status}</Badge>
      </div>
      <div className="user__actions">
        {actions.map((item) => (
          <Button
            key={item.action}
            size="sm"
            variant={item.variant}
            icon={item.icon}
            disabled={busy}
            onClick={() => onAct(user, item)}
            aria-label={`${item.label}: ${user.full_name}`}
          >
            {item.label}
          </Button>
        ))}
      </div>
    </li>
  )
}

export default function UsersPage() {
  const { openNav } = useOutletContext()
  const { status, users, counts, error, reload } = useUsers()
  const toast = useToast()
  const [tab, setTab] = useState('pending')
  const [busyId, setBusyId] = useState(null)
  const [dialog, setDialog] = useState(null) // { user, action }
  const [dialogError, setDialogError] = useState(null)

  const visible = useMemo(() => users.filter((user) => user.status === tab && user.role !== 'admin'), [users, tab])

  async function decide(user, item, reason) {
    setBusyId(user.user_id)
    setDialogError(null)
    try {
      await adminApi.decideUser({ userId: user.user_id, action: item.action, reason })
      toast.success(`${PAST[item.action]} ${user.full_name}.`)
      setDialog(null)
      await reload({ quiet: true })
    } catch (err) {
      const message = err?.message ?? 'The change could not be saved.'
      if (dialog) setDialogError(message)
      else toast.error(message)
      if (err?.code === 'invalid_transition') reload({ quiet: true })
    } finally {
      setBusyId(null)
    }
  }

  function act(user, item) {
    if (item.needsReason) {
      setDialogError(null)
      setDialog({ user, action: item })
    } else {
      decide(user, item)
    }
  }

  return (
    <>
      <TopBar onMenu={openNav} title="User & Access Management" subtitle="Platform accounts, roles, approvals, status and security">
        <Button size="sm" icon={RefreshCw} onClick={() => reload()}>Refresh</Button>
      </TopBar>

      <div className="page">
        <div className="page__inner">
          <div role="tablist" aria-label="Account status" className="tabs">
            {TABS.map((item) => (
              <button
                key={item.id}
                id={`tab-${item.id}`}
                role="tab"
                type="button"
                aria-selected={tab === item.id}
                aria-controls="users-panel"
                className={`tabs__tab ${tab === item.id ? 'tabs__tab--active' : ''}`}
                onClick={() => setTab(item.id)}
              >
                {item.label}
                <span className={`tabs__count ${item.id === 'pending' && counts.pending ? 'tabs__count--alert' : ''}`}>
                  {item.id === 'approved' ? Math.max((counts.approved ?? 0) - 1, 0) : (counts[item.id] ?? 0)}
                </span>
              </button>
            ))}
          </div>

          <section id="users-panel" role="tabpanel" aria-labelledby={`tab-${tab}`} className="card users">
            {status === 'loading' ? (
              <div className="users__skeleton" aria-busy="true">
                <Skeleton height={56} />
                <Skeleton height={56} />
                <Skeleton height={56} />
              </div>
            ) : null}
            {status === 'error' ? (
              <Banner tone="danger" role="alert" actions={<Button size="sm" onClick={() => reload()}>Try again</Button>}>
                {error?.message ?? 'Accounts could not be loaded.'}
              </Banner>
            ) : null}
            {status === 'ready' && visible.length === 0 ? (
              <EmptyState icon={Users} title={tab === 'pending' ? 'No registrations waiting' : `No ${tab} accounts`}>
                {tab === 'pending'
                  ? 'New requests from students and researchers appear here for review.'
                  : `Accounts you mark as ${tab} are listed here.`}
              </EmptyState>
            ) : null}
            {status === 'ready' && visible.length > 0 ? (
              <>
                <p className="users__count">{plural(visible.length, 'account')}</p>
                <ul className="users__list">
                  {visible.map((user) => (
                    <UserRow key={user.user_id} user={user} onAct={act} busyId={busyId} />
                  ))}
                </ul>
              </>
            ) : null}
          </section>
        </div>
      </div>

      {dialog ? (
        <ReasonDialog
          target={dialog}
          busy={busyId === dialog.user.user_id}
          error={dialogError}
          onCancel={() => setDialog(null)}
          onConfirm={(reason) => decide(dialog.user, dialog.action, reason)}
        />
      ) : null}
    </>
  )
}
