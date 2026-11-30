import { Check, Trash2 } from 'lucide-react'
import { useCallback, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { useConversations } from '../../context/ConversationsContext.jsx'
import { useIdentity } from '../../context/IdentityContext.jsx'
import { useToast } from '../../context/ToastContext.jsx'
import { IDENTITIES, roleLabel } from '../../config/roles.js'
import { useDismiss } from '../../hooks/useDismiss.js'
import RoleIcon from '../common/RoleIcon.jsx'

/** The profile area at the bottom of the sidebar: who you are, and a way to switch (development only). */
export default function IdentityMenu() {
  const { userId, role, signIn } = useIdentity()
  const { clearAll } = useConversations()
  const toast = useToast()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const ref = useRef(null)
  const close = useCallback(() => setOpen(false), [])
  useDismiss(ref, close, open)

  function choose(nextUserId) {
    setOpen(false)
    if (nextUserId === userId) return
    signIn(nextUserId)
    navigate('/')
  }

  function clearHistory() {
    clearAll()
    setOpen(false)
    navigate('/')
    toast.info('Conversation history cleared from this tab.')
  }

  return (
    <div className="identity" ref={ref}>
      {open ? (
        <div className="identity__menu" role="menu" aria-label="Development identity">
          <p className="identity__menu-title">Development identity</p>
          {IDENTITIES.map((identity) => (
            <button
              key={identity.userId}
              type="button"
              role="menuitemradio"
              aria-checked={identity.userId === userId}
              className="identity__option"
              onClick={() => choose(identity.userId)}
            >
              <span className="avatar avatar--sm">
                <RoleIcon role={identity.role} size={14} />
              </span>
              <span className="identity__option-text">
                <span>{roleLabel(identity.role)}</span>
                <span className="mono identity__id">{identity.userId}</span>
              </span>
              {identity.userId === userId ? <Check size={15} aria-hidden="true" /> : null}
            </button>
          ))}
          <div className="identity__sep" />
          <button type="button" role="menuitem" className="identity__option identity__option--plain" onClick={clearHistory}>
            <Trash2 size={15} aria-hidden="true" />
            <span>Clear conversation history</span>
          </button>
          <p className="identity__note">
            Prototype only. The backend trusts the user ID it receives, so this switch is not a login.
          </p>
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
          <span className="identity__role">{roleLabel(role)}</span>
          <span className="mono identity__id">{userId}</span>
        </span>
      </button>
    </div>
  )
}
