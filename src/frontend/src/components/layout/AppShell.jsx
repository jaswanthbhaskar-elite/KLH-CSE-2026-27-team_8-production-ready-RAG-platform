import { Outlet, useLocation } from 'react-router-dom'

import { ConversationsProvider } from '../../context/ConversationsContext.jsx'
import { useAuth } from '../../context/AuthContext.jsx'
import { useNarrow } from '../../hooks/useNarrow.js'
import { useRail } from '../../hooks/useRail.js'
import Sidebar from './Sidebar.jsx'
import { useEffect, useState } from 'react'
function Shell() {
  const [navOpen, setNavOpen] = useState(false)
  const { collapsed, toggle } = useRail()
  const narrow = useNarrow()
  const location = useLocation()

  useEffect(() => {
    setNavOpen(false)
  }, [location.pathname])

  return (
    <div className={`app ${collapsed ? 'app--rail' : ''}`}>
      <a className="skip-link" href="#main">Skip to content</a>
      <Sidebar open={navOpen} onClose={() => setNavOpen(false)} collapsed={collapsed && !narrow} onToggleRail={toggle} />
      {navOpen ? <div className="app__scrim" onClick={() => setNavOpen(false)} aria-hidden="true" /> : null}
      <main className="app__main" id="main" tabIndex={-1}>
        <Outlet context={{ openNav: () => setNavOpen(true) }} />
      </main>
    </div>
  )
}

export default function AppShell() {
  const { userId } = useAuth()
  // key: a different account discards the previous user's in-memory history completely
  return (
    <ConversationsProvider key={userId} userId={userId}>
      <Shell />
    </ConversationsProvider>
  )
}
