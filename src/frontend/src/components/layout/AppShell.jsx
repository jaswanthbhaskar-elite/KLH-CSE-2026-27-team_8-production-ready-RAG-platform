import { useEffect, useState } from 'react'
import { Outlet, useLocation } from 'react-router-dom'

import { ConversationsProvider } from '../../context/ConversationsContext.jsx'
import { useAuth } from '../../context/AuthContext.jsx'
import Sidebar from './Sidebar.jsx'

function Shell() {
  const [navOpen, setNavOpen] = useState(false)
  const location = useLocation()

  useEffect(() => {
    setNavOpen(false)
  }, [location.pathname])

  return (
    <div className="app">
      <Sidebar open={navOpen} onClose={() => setNavOpen(false)} />
      {navOpen ? <div className="app__scrim" onClick={() => setNavOpen(false)} aria-hidden="true" /> : null}
      <main className="app__main" id="main">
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
