// Pure helpers for the administrator two-step sign-in. No browser APIs, so they are unit tested.
// The backend validates every value again; nothing here grants access.

const OTP = /^\d{6}$/
const RECOVERY = /^[ABCDEFGHJKMNPQRSTUVWXYZ23456789]{10}$/

/** Authenticator apps show "123 456"; people paste it with the space. */
export function normalizeOtp(value) {
  return String(value ?? '').replace(/[\s-]/g, '')
}

export function validateOtp(value) {
  const digits = normalizeOtp(value)
  if (!digits) return 'Enter the 6-digit code from your authenticator app.'
  if (!OTP.test(digits)) return 'The code is 6 digits.'
  return null
}

export function normalizeRecoveryCode(value) {
  return String(value ?? '').replace(/[\s-]/g, '').toUpperCase()
}

export function validateRecoveryCode(value) {
  const code = normalizeRecoveryCode(value)
  if (!code) return 'Enter one of your recovery codes.'
  if (!RECOVERY.test(code)) return 'A recovery code has 10 letters and digits, like ABCDE-23456.'
  return null
}

/**
 * Decide what /auth/login answered. A response counts as a signed-in session ONLY when it carries
 * both the user and the CSRF token; a challenge is never mistaken for a session.
 */
export function classifyLogin(body) {
  if (body && typeof body === 'object') {
    if (body.status === 'mfa_required' || body.status === 'mfa_enrollment_required') {
      if (typeof body.challenge_token === 'string' && body.challenge_token && !('user' in body)) {
        return {
          kind: 'mfa',
          step: body.status === 'mfa_required' ? 'verify' : 'enroll',
          challengeToken: body.challenge_token,
          expiresIn: Number.isFinite(body.expires_in) ? body.expires_in : null,
        }
      }
    } else if (body.user && typeof body.user === 'object' && typeof body.csrf_token === 'string' && body.csrf_token) {
      return { kind: 'session', session: body }
    }
  }
  return { kind: 'unexpected' }
}

/** Error codes after which the challenge is useless and the person must start from the password. */
export function mustRestart(error) {
  return error?.code === 'mfa_challenge_invalid'
}

export function mfaErrorMessage(error) {
  switch (error?.code) {
    case 'invalid_mfa_code':
      return 'That code was not accepted. It may be wrong or already used. Wait for the next code and try again.'
    case 'invalid_credentials':
      return 'Password is incorrect.'
    case 'mfa_challenge_invalid':
      return 'This sign-in expired. Enter your password to start again.'
    case 'not_admin_account':
      return 'This account is not an administrator. Use the student sign-in.'
    case 'mfa_already_enrolled':
      return 'Two-step verification is already set up for this account. Sign in with your code.'
    default:
      return error?.message ?? 'Sign-in failed.'
  }
}

export function recoveryCodesText(codes, account) {
  return [
    'Knowledge Platform recovery codes',
    account ? `Account: ${account}` : null,
    '',
    'Each code works once. Keep them somewhere safe and private.',
    '',
    ...codes,
    '',
  ]
    .filter((line) => line !== null)
    .join('\n')
}
