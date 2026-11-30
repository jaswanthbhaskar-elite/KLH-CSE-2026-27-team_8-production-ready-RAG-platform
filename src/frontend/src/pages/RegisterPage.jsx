import { UserPlus } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { authApi } from '../api/index.js'
import AuthLayout from '../components/auth/AuthLayout.jsx'
import Field from '../components/auth/Field.jsx'
import Banner from '../components/common/Banner.jsx'
import Button from '../components/common/Button.jsx'
import {
  fieldForErrorCode,
  MIN_PASSWORD_LENGTH,
  validateConfirm,
  validateEmail,
  validateName,
  validateNewPassword,
} from '../utils/validation.js'

export default function RegisterPage() {
  const navigate = useNavigate()
  const [form, setForm] = useState({ fullName: '', email: '', password: '', confirm: '', role: 'student' })
  const [errors, setErrors] = useState({})
  const [failure, setFailure] = useState(null)
  const [busy, setBusy] = useState(false)

  const set = (name) => (event) => setForm((current) => ({ ...current, [name]: event.target.value }))

  async function submit(event) {
    event.preventDefault()
    const next = {
      fullName: validateName(form.fullName),
      email: validateEmail(form.email),
      password: validateNewPassword(form.password),
      confirm: validateConfirm(form.password, form.confirm),
    }
    setErrors(next)
    setFailure(null)
    if (Object.values(next).some(Boolean)) return

    setBusy(true)
    try {
      await authApi.register({
        fullName: form.fullName.trim(),
        email: form.email.trim(),
        password: form.password,
        requestedRole: form.role,
      })
      navigate('/pending', { replace: true, state: { email: form.email.trim(), justRegistered: true } })
    } catch (error) {
      const field = fieldForErrorCode(error?.code)
      if (field) setErrors({ [field]: error.message })
      else setFailure(error?.message ?? 'Registration failed.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout
      title="Request an account"
      lead="An administrator reviews every registration before you can sign in."
      footer={
        <>
          Already approved? <Link to="/login">Sign in</Link>
        </>
      }
    >
      {failure ? <Banner tone="danger" role="alert">{failure}</Banner> : null}
      <form className="auth__form" onSubmit={submit} noValidate>
        <Field label="Full name" autoComplete="name" value={form.fullName} onChange={set('fullName')} error={errors.fullName} autoFocus />
        <Field
          label="University email"
          type="email"
          autoComplete="email"
          value={form.email}
          onChange={set('email')}
          error={errors.email}
        />
        <Field
          label="I am a"
          as="select"
          value={form.role}
          onChange={set('role')}
          hint="Administrator accounts cannot be requested. They are created on the server."
        >
          <option value="student">Student</option>
          <option value="researcher">Researcher</option>
        </Field>
        <Field
          label="Password"
          type="password"
          autoComplete="new-password"
          value={form.password}
          onChange={set('password')}
          error={errors.password}
          hint={`At least ${MIN_PASSWORD_LENGTH} characters.`}
        />
        <Field
          label="Confirm password"
          type="password"
          autoComplete="new-password"
          value={form.confirm}
          onChange={set('confirm')}
          error={errors.confirm}
        />
        <Button type="submit" variant="primary" icon={UserPlus} disabled={busy} className="auth__submit">
          {busy ? 'Sending request' : 'Request account'}
        </Button>
      </form>
    </AuthLayout>
  )
}
