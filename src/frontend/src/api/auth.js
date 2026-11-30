import { ApiError, documentsError } from './errors.js'

function body(result) {
  if (!result.ok) throw documentsError(result.status, result.body)
  if (result.body === null || typeof result.body !== 'object') {
    throw new ApiError({ kind: 'unexpected', message: `The server sent an unexpected response (HTTP ${result.status}).`, status: result.status })
  }
  return result.body
}

/** /auth endpoints. Errors carry the backend's error_code (account_pending, invalid_credentials, ...). */
export function createAuthApi(client) {
  return {
    register({ fullName, email, password, requestedRole, signal }) {
      return client
        .request('/auth/register', {
          method: 'POST',
          json: { full_name: fullName, email, password, requested_role: requestedRole },
          signal,
        })
        .then(body)
    },

    /** Resolves a session OR a two-step challenge for administrators; callers classify it (utils/mfa.js). */
    login({ email, password, portal, signal }) {
      const json = { email, password }
      if (portal) json.portal = portal
      return client.request('/auth/login', { method: 'POST', json, signal }).then(body)
    },

    mfaVerify({ challengeToken, method = 'totp', code, signal }) {
      return client
        .request('/auth/mfa/verify', { method: 'POST', json: { challenge_token: challengeToken, method, code }, signal })
        .then(body)
    },

    mfaEnrollStart({ challengeToken, password, signal }) {
      return client
        .request('/auth/mfa/enroll/start', { method: 'POST', json: { challenge_token: challengeToken, password }, signal })
        .then(body)
    },

    mfaEnrollConfirm({ challengeToken, code, signal }) {
      return client
        .request('/auth/mfa/enroll/confirm', { method: 'POST', json: { challenge_token: challengeToken, code }, signal })
        .then(body)
    },

    /** Restores the session after a page reload. Resolves null when nobody is signed in. */
    async me({ signal } = {}) {
      const result = await client.request('/auth/me', { signal })
      if (result.status === 401) return null
      return body(result)
    },

    logout({ signal } = {}) {
      return client.request('/auth/logout', { method: 'POST', signal }).then(body)
    },
  }
}
