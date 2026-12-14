import { LogOut, Trash2 } from 'lucide-react'
import { useCallback, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { roleLabel } from '../../config/roles.js'
import { useAuth } from '../../context/AuthContext.jsx'
import { useConversations } from '../../context/ConversationsContext.jsx'
import { useToast } from '../../context/ToastContext.jsx'
import { useDismiss } from '../../hooks/useDismiss.js'
import { ConfirmDialog } from '../common/Modal.jsx'
import RoleIcon from '../common/RoleIcon.jsx'

/** The profile area at the bottom of the sidebar: who is signed in, history and sign out. */
export default function AccountMenu() {
  const { user, role, logout } = useAuth()
  const { clearAll } = useConversations()
  const toast = useToast()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const ref = useRef(null)
  const close = useCallback(() => setOpen(false), [])
  useDismiss(ref, close, open)

  async function clearHistory() {
    setBusy(true)
    try {
      const count = await clearAll()
      setConfirming(false)
      navigate('/chat')
      toast.success(count === 1 ? 'Deleted 1 chat.' : `Deleted ${count} chats.`)
    } catch (failure) {
      toast.error(failure?.message || 'Your chat history could not be deleted.')
    } finally {
      setBusy(false)
    }
  }

  async function signOut() {
    setOpen(false)
    await logout()
    navigate('/login', { replace: true })
  }

  return (
    <div className="identity" ref={ref}>
      {open ? (
        <div className="identity__menu" role="menu" aria-label="Account">
          <div className="identity__summary">
            <span className="identity__name">{user.full_name}</span>
            <span className="identity__email">{user.email}</span>
          </div>
          <div className="identity__sep" />
          <button type="button" role="menuitem" className="identity__option identity__option--plain" onClick={() => { setOpen(false); setConfirming(true) }}>
            <Trash2 size={15} aria-hidden="true" />
            <span>Delete all chats</span>
          </button>
          <button type="button" role="menuitem" className="identity__option identity__option--plain" onClick={signOut}>
            <LogOut size={15} aria-hidden="true" />
            <span>Sign out</span>
          </button>
        </div>
      ) : null}

      <button
        type="button"
        className="identity__trigger"
        onClick={() => setOpen((value) => !value)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Account: ${user.full_name}, ${roleLabel(role)}`}
      >
        <span className="avatar">
          <RoleIcon role={role} />
        </span>
        <span className="identity__who sidebar__label">
          <span className="identity__role">{user.full_name}</span>
          <span className="identity__id">{roleLabel(role)}</span>
        </span>
      </button>
      {confirming ? (
        <ConfirmDialog title="Delete all chats?" confirmLabel="Delete all chats" busy={busy} onCancel={() => setConfirming(false)} onConfirm={clearHistory}>
          Every chat in your account, with its questions and answers, will be deleted. Saved answers are not affected. This cannot be undone.
        </ConfirmDialog>
      ) : null}
    </div>
  )
}
