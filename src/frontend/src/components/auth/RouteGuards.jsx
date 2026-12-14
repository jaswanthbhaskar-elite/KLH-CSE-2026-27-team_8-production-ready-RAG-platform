import { Navigate, Outlet, useLocation, useOutletContext } from 'react-router-dom'

import { canManageUsers } from '../../config/roles.js'
import { useAuth } from '../../context/AuthContext.jsx'
import Button from '../common/Button.jsx'
import EmptyState from '../common/EmptyState.jsx'
import { CloudOff } from 'lucide-react'
import TopBar from '../layout/TopBar.jsx'
import AuthLayout from './AuthLayout.jsx'

export function Splash({ children = 'Loading' }) {
  return (
    <div className="splash" role="status" aria-live="polite">
      <span className="splash__spinner" aria-hidden="true" />
      {children}
    </div>
  )
}

/** Wraps routes that need a signed-in, approved account. Unknown visitors go to /login. */
export function RequireAuth() {
  const { status, retry, error } = useAuth()
  const location = useLocation()

  if (status === 'loading') return <Splash>Checking your session</Splash>
  if (status === 'error') {
    return (
      <AuthLayout title="Cannot reach the backend" lead={error?.message}>
        <Button variant="primary" onClick={retry}>
          Try again
        </Button>
      </AuthLayout>
    )
  }
  if (status === 'anonymous') return <Navigate to="/login" replace state={{ from: location.pathname }} />
  return <Outlet />
}

/** Signed-in users do not need the sign-in or registration screens. */
export function PublicOnly() {
  const { status } = useAuth()
  if (status === 'loading') return <Splash>Checking your session</Splash>
  if (status === 'authenticated') return <Navigate to="/" replace />
  return <Outlet />
}

/**
 * Hides pages from other roles. This is a convenience for the interface; the
 * server refuses these requests for anyone who is not an administrator.
 */
export function RequireAdmin() {
  const { role } = useAuth()
  const outlet = useOutletContext() // forwarded so nested pages still get openNav
  if (!canManageUsers(role)) {
    return (
      <>
        <TopBar onMenu={outlet?.openNav} title="Administrators only" />
        <div className="chat__empty-wrap">
          <EmptyState icon={CloudOff} title="This page is for administrators">
            Your account does not have access to it.
          </EmptyState>
        </div>
      </>
    )
  }
  return <Outlet context={outlet} />
}

/** Notifications belong to student accounts. A convenience for the interface; the server refuses every other role. */
export function RequireStudent() {
  const { role } = useAuth()
  const outlet = useOutletContext()
  if (role !== 'student') {
    return (
      <>
        <TopBar onMenu={outlet?.openNav} title="Students only" />
        <div className="chat__empty-wrap">
          <EmptyState icon={CloudOff} title="Notifications are for student accounts">
            Your account does not have a student notification inbox.
          </EmptyState>
        </div>
      </>
    )
  }
  return <Outlet context={outlet} />
}
