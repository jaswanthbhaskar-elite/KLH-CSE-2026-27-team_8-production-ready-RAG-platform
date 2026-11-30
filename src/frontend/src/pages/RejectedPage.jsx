import { ShieldOff } from 'lucide-react'
import { Link, useLocation } from 'react-router-dom'

import AuthLayout from '../components/auth/AuthLayout.jsx'

/** Shown for rejected registrations and suspended accounts. Both have no access. */
export default function RejectedPage() {
  const { state } = useLocation()
  const suspended = state?.code === 'account_suspended'
  return (
    <AuthLayout
      title={suspended ? 'Account suspended' : 'Registration not approved'}
      lead={suspended ? 'This account cannot be used right now.' : 'An administrator declined this registration.'}
    >
      <div className="auth__status auth__status--blocked">
        <ShieldOff size={18} aria-hidden="true" />
        <p>
          {state?.reason ?? 'Access is not available for this account.'} Contact an administrator if you think this is a
          mistake.
        </p>
      </div>
      <Link to="/login" className="btn auth__submit">Back to sign in</Link>
    </AuthLayout>
  )
}
