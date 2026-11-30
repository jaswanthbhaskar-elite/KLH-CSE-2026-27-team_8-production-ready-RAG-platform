// Client-side checks for the sign-in and registration forms. They give quick feedback only.
// The backend validates everything again and is the authority (auth/passwords.py).

export const MIN_PASSWORD_LENGTH = 10
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/

export function validateEmail(value) {
  const email = value.trim()
  if (!email) return 'Enter your university email.'
  if (email.length > 254 || !EMAIL.test(email)) return 'Enter a valid email address.'
  return null
}

export function validateName(value) {
  const name = value.trim()
  if (name.length < 2) return 'Enter your full name.'
  if (name.length > 100) return 'Use 100 characters or fewer.'
  return null
}

export function validateNewPassword(value) {
  if (value.length < MIN_PASSWORD_LENGTH) return `Use at least ${MIN_PASSWORD_LENGTH} characters.`
  return null
}

export function validateConfirm(password, confirm) {
  if (!confirm) return 'Repeat your password.'
  if (password !== confirm) return 'The passwords do not match.'
  return null
}

/** Map a backend error code to the form field it belongs to (or null for a general message). */
export function fieldForErrorCode(code) {
  switch (code) {
    case 'email_already_registered':
    case 'email_domain_not_allowed':
    case 'invalid_email':
      return 'email'
    case 'weak_password':
      return 'password'
    default:
      return null
  }
}
