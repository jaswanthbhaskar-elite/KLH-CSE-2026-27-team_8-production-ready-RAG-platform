import { Files, MessageSquare, Plus, Users, X } from 'lucide-react'
import { NavLink, useMatch, useNavigate } from 'react-router-dom'

import { useConversations } from '../../context/ConversationsContext.jsx'
import { useAuth } from '../../context/AuthContext.jsx'
import { canManageDocuments, canManageUsers } from '../../config/roles.js'
import { useHealth } from '../../hooks/useHealth.js'
import { IconButton } from '../common/Button.jsx'
import Logo from '../common/Logo.jsx'
import AccountMenu from './AccountMenu.jsx'

const HEALTH_TEXT = { checking: 'Checking API', online: 'API online', offline: 'API offline' }

export default function Sidebar({ open, onClose }) {
  const { role } = useAuth()
  const { conversations, remove } = useConversations()
  const navigate = useNavigate()
  const activeMatch = useMatch('/c/:conversationId')
  const activeId = activeMatch?.params.conversationId
  const health = useHealth()

  function deleteConversation(id) {
    remove(id)
    if (id === activeId) navigate('/')
  }

  return (
    <aside className={`sidebar ${open ? 'sidebar--open' : ''}`} aria-label="Primary">
      <div className="sidebar__top">
        <Logo />
        <IconButton icon={X} label="Close menu" className="sidebar__close" onClick={onClose} />
      </div>

      <button type="button" className="new-chat" onClick={() => navigate('/')}>
        <Plus size={16} aria-hidden="true" />
        New conversation
      </button>

      <nav className="nav" aria-label="Sections">
        <NavLink to="/" end className={({ isActive }) => `nav__item ${isActive || activeId ? 'nav__item--active' : ''}`}>
          <MessageSquare size={16} aria-hidden="true" />
          Chat
        </NavLink>
        {canManageDocuments(role) ? (
          <NavLink to="/documents" className={({ isActive }) => `nav__item ${isActive ? 'nav__item--active' : ''}`}>
            <Files size={16} aria-hidden="true" />
            Documents
          </NavLink>
        ) : null}
        {canManageUsers(role) ? (
          <NavLink to="/users" className={({ isActive }) => `nav__item ${isActive ? 'nav__item--active' : ''}`}>
            <Users size={16} aria-hidden="true" />
            Users
          </NavLink>
        ) : null}
      </nav>

      <div className="history" aria-label="Conversations">
        <p className="history__title">Recent</p>
        {conversations.length === 0 ? (
          <p className="history__empty">Conversations from this tab appear here. They are cleared when you close it.</p>
        ) : (
          <ul className="history__list">
            {conversations.map((conversation) => (
              <li key={conversation.id} className={`history__item ${conversation.id === activeId ? 'history__item--active' : ''}`}>
                <NavLink to={`/c/${conversation.id}`} className="history__link" title={conversation.title}>
                  {conversation.title}
                </NavLink>
                <IconButton
                  icon={X}
                  size="sm"
                  label={`Delete conversation: ${conversation.title}`}
                  className="history__delete"
                  onClick={() => deleteConversation(conversation.id)}
                />
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="sidebar__bottom">
        <div className={`health health--${health}`} role="status">
          <span className="health__dot" aria-hidden="true" />
          {HEALTH_TEXT[health]}
        </div>
        <AccountMenu />
      </div>
    </aside>
  )
}
