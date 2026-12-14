import { BarChart3, Bookmark, Files, Home, Library, MessageSquare, Bell, BellRing, Network, PanelLeftClose, PanelLeftOpen, Plus, Users, X } from 'lucide-react'
import { NavLink, useLocation, useNavigate } from 'react-router-dom'

import { allowedScopes, roleLabel } from '../../config/roles.js'
import { useAuth } from '../../context/AuthContext.jsx'
import { useUnreadCount } from '../../hooks/useUnreadCount.js'
import { useHealth } from '../../hooks/useHealth.js'
import { badgeText } from '../../utils/alerts.js'
import { isActivePath, navGroups } from '../../utils/nav.js'
import { IconButton } from '../common/Button.jsx'
import Logo, { LogoMark } from '../common/Logo.jsx'
import AccountMenu from './AccountMenu.jsx'
import ChatHistory from './ChatHistory.jsx'

const ICONS = { home: Home, chat: MessageSquare, library: Library, saved: Bookmark, analytics: BarChart3, investigate: Network, documents: Files, users: Users, notifications: Bell, alerts: BellRing }
const HEALTH_TEXT = { checking: 'Checking API', online: 'API online', offline: 'API offline' }

export default function Sidebar({ open, onClose, collapsed, onToggleRail }) {
  const { role } = useAuth()
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const health = useHealth()
  const unread = useUnreadCount(role === 'student')

  return (
    <aside className={`sidebar ${open ? 'sidebar--open' : ''}`} aria-label="Primary">
      <div className="sidebar__top">
        {collapsed ? <LogoMark size={32} /> : <Logo />}
        <IconButton icon={X} label="Close menu" className="sidebar__close" onClick={onClose} />
        <IconButton
          icon={collapsed ? PanelLeftOpen : PanelLeftClose}
          label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          className="sidebar__rail-toggle"
          aria-pressed={collapsed}
          onClick={onToggleRail}
        />
      </div>

      <button type="button" className="new-chat" onClick={() => navigate('/chat')} title="New chat" aria-label="New chat">
        <span className="new-chat__plus"><Plus size={15} aria-hidden="true" /></span>
        <span className="sidebar__label new-chat__text">New chat</span>
      </button>

      <p className="sidebar__access sidebar__label">
        <span className="sidebar__access-dot" aria-hidden="true" />
        {roleLabel(role)} · {allowedScopes(role).length} collections
      </p>

      <nav className="nav" aria-label="Sections">
        {navGroups(role).map((group) => (
          <div key={group.id} className="nav__group" role="group" aria-label={group.title}>
            <p className="nav__title">{group.title}</p>
            {group.items.map((item) => {
              const Icon = ICONS[item.id]
              const active = isActivePath(item, pathname)
              return (
                <NavLink
                  key={item.id}
                  to={item.to}
                  end={item.end}
                  title={item.label}
                  aria-label={item.label}
                  aria-current={active ? 'page' : undefined}
                  className={`nav__item ${active ? 'nav__item--active' : ''}`}
                >
                  <span className="nav__icon"><Icon size={16} aria-hidden="true" /></span>
                  <span className="sidebar__label nav__text">{item.label}</span>
                  {item.id === 'notifications' && badgeText(unread) ? (
                    <span className="nav__badge" aria-label={`${unread} unread`}>{badgeText(unread)}</span>
                  ) : null}
                </NavLink>
              )
            })}
          </div>
        ))}
      </nav>

      <ChatHistory />

      <div className="sidebar__bottom">
        <div className={`health health--${health}`} role="status" title={HEALTH_TEXT[health]}>
          <span className="health__dot" aria-hidden="true" />
          <span className="sidebar__label">{HEALTH_TEXT[health]}</span>
        </div>
        <AccountMenu />
      </div>
    </aside>
  )
}
