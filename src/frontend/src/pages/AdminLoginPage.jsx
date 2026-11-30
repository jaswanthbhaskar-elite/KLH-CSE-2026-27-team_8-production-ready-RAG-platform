import { ArrowLeft, Check, Copy, Download, KeyRound, LogIn, ShieldCheck } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'

import { authApi } from '../api/index.js'
import AuthLayout from '../components/auth/AuthLayout.jsx'
import Field from '../components/auth/Field.jsx'
import PortalSwitch from '../components/auth/PortalSwitch.jsx'
import Banner from '../components/common/Banner.jsx'
import Button from '../components/common/Button.jsx'
import { useAuth } from '../context/AuthContext.jsx'
import { validateEmail } from '../utils/validation.js'
import {
  mfaErrorMessage,
  mustRestart,
  normalizeOtp,
  normalizeRecoveryCode,
  recoveryCodesText,
  validateOtp,
  validateRecoveryCode,
} from '../utils/mfa.js'

const BLOCKED = { account_pending: '/pending', account_rejected: '/rejected', account_suspended: '/rejected' }

/**
 * Administrator entrance. Steps:
 *   password -> code            (authenticator already set up)
 *   password -> confirm password -> scan QR + first code -> save recovery codes   (first time)
 * The browser holds only a short-lived, single-use challenge until the server accepts the code.
 * Nothing here signs anyone in; the server sets the session cookie in its answer to the last step.
 */
export default function AdminLoginPage() {
  const { login, completeSignIn, notice, dismissNotice } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()

  const [step, setStep] = useState('password') // password | code | enroll-password | enroll-scan | recovery
  const [email, setEmail] = useState(location.state?.email ?? '')
  const [password, setPassword] = useState('')
  const [challenge, setChallenge] = useState(null)
  const [enrolment, setEnrolment] = useState(null) // { qr_code, secret, account }
  const [code, setCode] = useState('')
  const [useRecovery, setUseRecovery] = useState(false)
  const [errors, setErrors] = useState({})
  const [failure, setFailure] = useState(location.state?.redirected ? 'This is an administrator account. Sign in here with your password and a code.' : null)
  const [busy, setBusy] = useState(false)
  const [signedIn, setSignedIn] = useState(null) // the session, held back until recovery codes are saved
  const [saved, setSaved] = useState(false)
  const [copied, setCopied] = useState(false)

  // Recovery codes are shown once. Warn before the tab is closed while they are unsaved.
  useEffect(() => {
    if (step !== 'recovery' || saved) return undefined
    const warn = (event) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [step, saved])

  function restart(message) {
    setStep('password')
    setChallenge(null)
    setEnrolment(null)
    setCode('')
    setPassword('')
    setUseRecovery(false)
    setErrors({})
    setFailure(message)
  }

  function fail(error) {
    const target = BLOCKED[error?.code]
    if (target) {
      navigate(target, { replace: true, state: { email: email.trim(), code: error.code, reason: error.message } })
      return
    }
    if (mustRestart(error)) {
      restart(mfaErrorMessage(error))
      return
    }
    setFailure(
      error?.status === 429 || error?.code === 'too_many_attempts'
        ? error.message
        : error?.kind === 'http' && error.status === 401 && !error.code
          ? 'Email or password is incorrect.'
          : mfaErrorMessage(error),
    )
  }

  async function run(action) {
    setFailure(null)
    setBusy(true)
    try {
      await action()
    } catch (error) {
      fail(error)
    } finally {
      setBusy(false)
    }
  }

  function submitPassword(event) {
    event.preventDefault()
    const next = { email: validateEmail(email), password: password ? null : 'Enter your password.' }
    setErrors(next)
    if (next.email || next.password) return
    run(async () => {
      const result = await login({ email: email.trim(), password, portal: 'admin' })
      setPassword('')
      if (result.kind === 'session') {
        // Never expected for an administrator; the server only issues a session after the second step.
        throw new Error('The server did not ask for two-step verification.')
      }
      dismissNotice()
      setChallenge(result.challengeToken)
      setCode('')
      setStep(result.step === 'verify' ? 'code' : 'enroll-password')
    })
  }

  function submitCode(event) {
    event.preventDefault()
    const problem = useRecovery ? validateRecoveryCode(code) : validateOtp(code)
    setErrors({ code: problem })
    if (problem) return
    run(async () => {
      const session = await authApi.mfaVerify({
        challengeToken: challenge,
        method: useRecovery ? 'recovery_code' : 'totp',
        code: useRecovery ? normalizeRecoveryCode(code) : normalizeOtp(code),
      })
      completeSignIn(session)
      navigate(location.state?.from && location.state.from !== '/login/admin' ? location.state.from : '/', { replace: true })
    })
  }

  function submitEnrollPassword(event) {
    event.preventDefault()
    if (!password) {
      setErrors({ password: 'Enter your password again to continue.' })
      return
    }
    setErrors({})
    run(async () => {
      const info = await authApi.mfaEnrollStart({ challengeToken: challenge, password })
      setPassword('')
      setEnrolment({ qr_code: info.qr_code, secret: info.secret, account: info.account })
      setCode('')
      setStep('enroll-scan')
    })
  }

  function submitEnrollCode(event) {
    event.preventDefault()
    const problem = validateOtp(code)
    setErrors({ code: problem })
    if (problem) return
    run(async () => {
      const session = await authApi.mfaEnrollConfirm({ challengeToken: challenge, code: normalizeOtp(code) })
      setSignedIn(session)
      setEnrolment((current) => ({ ...current, secret: null, qr_code: null })) // no longer needed in memory
      setStep('recovery')
    })
  }

  async function copyCodes() {
    try {
      await navigator.clipboard.writeText(recoveryCodesText(signedIn.recovery_codes, signedIn.user?.email))
      setCopied(true)
    } catch {
      setFailure('Copying was blocked by the browser. Download the codes instead, or write them down.')
    }
  }

  function downloadCodes() {
    const blob = new Blob([recoveryCodesText(signedIn.recovery_codes, signedIn.user?.email)], { type: 'text/plain' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = 'knowledge-platform-recovery-codes.txt'
    link.click()
    URL.revokeObjectURL(url)
  }

  function finish() {
    completeSignIn(signedIn)
    navigate('/', { replace: true })
  }

  const titles = {
    password: ['Administrator sign-in', 'Administrators sign in with a password and a code from an authenticator app.'],
    code: ['Enter your code', 'Open your authenticator app and enter the 6-digit code for Knowledge Platform.'],
    'enroll-password': ['Set up two-step verification', 'Administrator accounts need an authenticator app. Confirm your password to begin.'],
    'enroll-scan': ['Scan the QR code', 'Use Google Authenticator, Microsoft Authenticator, or any app that supports one-time codes.'],
    recovery: ['Save your recovery codes', 'If you lose your phone, each code signs you in once. They are shown only now.'],
  }
  const [title, lead] = titles[step]

  return (
    <AuthLayout
      variant="admin"
      badge="Administrator"
      title={title}
      lead={lead}
      switcher={step === 'password' ? <PortalSwitch current="admin" /> : null}
      footer={
        step === 'password' ? (
          <>
            Not an administrator? <Link to="/login">Student sign-in</Link>
          </>
        ) : null
      }
    >
      {notice && step === 'password' ? <Banner tone="warn" role="status">{notice}</Banner> : null}
      {failure ? <Banner tone="danger" role="alert">{failure}</Banner> : null}

      {step === 'password' ? (
        <form className="auth__form" onSubmit={submitPassword} noValidate>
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
            {busy ? 'Checking' : 'Continue'}
          </Button>
        </form>
      ) : null}

      {step === 'code' ? (
        <form className="auth__form" onSubmit={submitCode} noValidate>
          <Field
            key={useRecovery ? 'recovery' : 'totp'}
            label={useRecovery ? 'Recovery code' : 'Authentication code'}
            type="text"
            inputMode={useRecovery ? 'text' : 'numeric'}
            autoComplete="one-time-code"
            spellCheck={false}
            autoCapitalize="characters"
            maxLength={useRecovery ? 14 : 7}
            data-otp="true"
            value={code}
            onChange={(event) => setCode(event.target.value)}
            error={errors.code}
            hint={useRecovery ? 'Each recovery code works once.' : 'The code changes every 30 seconds.'}
            autoFocus
          />
          <Button type="submit" variant="primary" icon={ShieldCheck} disabled={busy} className="auth__submit">
            {busy ? 'Verifying' : 'Verify and sign in'}
          </Button>
          <div className="auth__alt">
            <button type="button" className="link-btn" onClick={() => { setUseRecovery((v) => !v); setCode(''); setErrors({}); setFailure(null) }}>
              {useRecovery ? 'Use my authenticator app' : 'Use a recovery code instead'}
            </button>
            <button type="button" className="link-btn" onClick={() => restart(null)}>
              <ArrowLeft size={13} aria-hidden="true" /> Start over
            </button>
          </div>
        </form>
      ) : null}

      {step === 'enroll-password' ? (
        <form className="auth__form" onSubmit={submitEnrollPassword} noValidate>
          <Field
            label="Confirm your password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            error={errors.password}
            autoFocus
          />
          <Button type="submit" variant="primary" icon={KeyRound} disabled={busy} className="auth__submit">
            {busy ? 'Checking' : 'Show QR code'}
          </Button>
          <div className="auth__alt">
            <button type="button" className="link-btn" onClick={() => restart(null)}>
              <ArrowLeft size={13} aria-hidden="true" /> Start over
            </button>
          </div>
        </form>
      ) : null}

      {step === 'enroll-scan' && enrolment ? (
        <form className="auth__form" onSubmit={submitEnrollCode} noValidate>
          <div className="qr">
            <img src={enrolment.qr_code} alt={`QR code to add ${enrolment.account} to an authenticator app`} width="196" height="196" />
          </div>
          <details className="auth__help">
            <summary>Cannot scan? Enter the key by hand</summary>
            <p className="mono qr__key">{enrolment.secret}</p>
            <p>Choose "time based" if the app asks. Keep this key private.</p>
          </details>
          <Field
            label="Code from the app"
            type="text"
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={7}
            data-otp="true"
            value={code}
            onChange={(event) => setCode(event.target.value)}
            error={errors.code}
            hint="Two-step verification turns on once this code is accepted."
          />
          <Button type="submit" variant="primary" icon={ShieldCheck} disabled={busy} className="auth__submit">
            {busy ? 'Verifying' : 'Turn on two-step verification'}
          </Button>
          <div className="auth__alt">
            <button type="button" className="link-btn" onClick={() => restart(null)}>
              <ArrowLeft size={13} aria-hidden="true" /> Start over
            </button>
          </div>
        </form>
      ) : null}

      {step === 'recovery' && signedIn ? (
        <div className="auth__form">
          <ul className="recovery-codes" aria-label="Recovery codes">
            {signedIn.recovery_codes.map((item) => (
              <li key={item} className="mono">{item}</li>
            ))}
          </ul>
          <div className="auth__alt">
            <Button size="sm" icon={copied ? Check : Copy} onClick={copyCodes}>{copied ? 'Copied' : 'Copy'}</Button>
            <Button size="sm" icon={Download} onClick={downloadCodes}>Download</Button>
          </div>
          <label className="check">
            <input type="checkbox" checked={saved} onChange={(event) => setSaved(event.target.checked)} />
            <span>I have saved these codes somewhere safe.</span>
          </label>
          <Button variant="primary" className="auth__submit" disabled={!saved} onClick={finish}>
            Continue to the platform
          </Button>
        </div>
      ) : null}
    </AuthLayout>
  )
}
