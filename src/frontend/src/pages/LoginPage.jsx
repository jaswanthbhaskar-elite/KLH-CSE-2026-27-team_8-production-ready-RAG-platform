import { LogIn } from 'lucide-react'
import { useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'

import AuthLayout from '../components/auth/AuthLayout.jsx'
import Field from '../components/auth/Field.jsx'
import PortalSwitch from '../components/auth/PortalSwitch.jsx'
import Banner from '../components/common/Banner.jsx'
import Button from '../components/common/Button.jsx'
import { useAuth } from '../context/AuthContext.jsx'
import { validateEmail } from '../utils/validation.js'

const BLOCKED = { account_pending: '/pending', account_rejected: '/rejected', account_suspended: '/rejected' }

export default function LoginPage() {
  const { login, notice, dismissNotice } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [email, setEmail] = useState(location.state?.email ?? '')
  const [password, setPassword] = useState('')
  const [errors, setErrors] = useState({})
  const [failure, setFailure] = useState(null)
  const [busy, setBusy] = useState(false)

  async function submit(event) {
    event.preventDefault()
    const next = { email: validateEmail(email), password: password ? null : 'Enter your password.' }
    setErrors(next)
    setFailure(null)
    if (next.email || next.password) return

    setBusy(true)
    try {
      const result = await login({ email: email.trim(), password, portal: 'student' })
      if (result.kind === 'mfa') {
        // An administrator used the student form. They are NOT signed in; send them to their own entrance.
        setPassword('')
        navigate('/login/admin', { replace: true, state: { email: email.trim(), redirected: true } })
        return
      }
      dismissNotice()
      navigate(location.state?.from && location.state.from !== '/login' ? location.state.from : '/', { replace: true })
    } catch (error) {
      const target = BLOCKED[error?.code]
      if (target) {
        navigate(target, { replace: true, state: { email: email.trim(), code: error.code, reason: error.message } })
        return
      }
      setFailure(
        error?.code === 'login_locked' || error?.status === 429
          ? error.message
          : error?.kind === 'http' && error.status === 401
            ? 'Email or password is incorrect.'
            : (error?.message ?? 'Sign-in failed.'),
      )
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout
      title="Student sign-in"
      lead="Use the account an administrator approved for you."
      switcher={<PortalSwitch current="student" />}
      footer={
        <>
          New here? <Link to="/register">Request an account</Link>
        </>
      }
    >
      {notice ? <Banner tone="warn" role="status">{notice}</Banner> : null}
      {failure ? <Banner tone="danger" role="alert">{failure}</Banner> : null}

      <form className="auth__form" onSubmit={submit} noValidate>
        <Field
          label="University email"
          type="email"
          autoComplete="username"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          error={errors.email}
          autoFocus
        />
        <Field
          label="Password"
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          error={errors.password}
        />
        <Button type="submit" variant="primary" icon={LogIn} disabled={busy} className="auth__submit">
          {busy ? 'Signing in' : 'Sign in'}
        </Button>
      </form>

      <details className="auth__help">
        <summary>Forgot your password?</summary>
        <p>
          This system has no email service, so passwords cannot be reset automatically. Ask an administrator to set a new one
          for you. They can do it from the server with <span className="mono">python -m auth.manage reset-password</span>.
        </p>
      </details>
    </AuthLayout>
  )
}
