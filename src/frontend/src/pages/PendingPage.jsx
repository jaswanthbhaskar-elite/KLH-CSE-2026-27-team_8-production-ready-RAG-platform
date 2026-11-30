import { Clock3 } from 'lucide-react'
import { Link, useLocation } from 'react-router-dom'

import AuthLayout from '../components/auth/AuthLayout.jsx'

export default function PendingPage() {
  const { state } = useLocation()
  return (
    <AuthLayout
      title={state?.justRegistered ? 'Request received' : 'Waiting for approval'}
      lead="An administrator has to approve your account before you can use the platform."
    >
      <div className="auth__status auth__status--pending">
        <Clock3 size={18} aria-hidden="true" />
        <p>
          {state?.email ? (
            <>
              We will approve <strong>{state.email}</strong> after review.
            </>
          ) : (
            'Your registration is in the review queue.'
          )}{' '}
          Nothing is sent by email, so come back and sign in later. If your account is approved, sign-in will work.
        </p>
      </div>
      <Link to="/login" state={{ email: state?.email }} className="btn btn--primary auth__submit">Go to sign in</Link>
    </AuthLayout>
  )
}
