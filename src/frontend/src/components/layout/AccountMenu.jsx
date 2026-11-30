import { LogOut, Trash2 } from 'lucide-react'
import { useCallback, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { roleLabel } from '../../config/roles.js'
import { useAuth } from '../../context/AuthContext.jsx'
import { useConversations } from '../../context/ConversationsContext.jsx'
import { useToast } from '../../context/ToastContext.jsx'
import { useDismiss } from '../../hooks/useDismiss.js'
import RoleIcon from '../common/RoleIcon.jsx'

/** The profile area at the bottom of the sidebar: who is signed in, history and sign out. */
export default function AccountMenu() {
  const { user, role, logout } = useAuth()
  const { clearAll } = useConversations()
  const toast = useToast()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const ref = useRef(null)
  const close = useCallback(() => setOpen(false), [])
  useDismiss(ref, close, open)

  function clearHistory() {
    clearAll()
    setOpen(false)
    navigate('/')
    toast.info('Conversation history cleared from this tab.')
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
          <button type="button" role="menuitem" className="identity__option identity__option--plain" onClick={clearHistory}>
            <Trash2 size={15} aria-hidden="true" />
            <span>Clear conversation history</span>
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
      >
        <span className="avatar">
          <RoleIcon role={role} />
        </span>
        <span className="identity__who">
          <span className="identity__role">{user.full_name}</span>
          <span className="identity__id">{roleLabel(role)}</span>
        </span>
      </button>
    </div>
  )
}
