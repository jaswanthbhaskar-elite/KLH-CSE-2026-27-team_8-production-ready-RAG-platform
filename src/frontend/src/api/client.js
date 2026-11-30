import { ApiError, readJson, UNREACHABLE_MESSAGE } from './errors.js'

/**
 * Small fetch wrapper: base URL, JSON, timeout, cancellation.
 * It resolves with { status, ok, body } for ANY HTTP response (the backend
 * puts structured errors in the body) and throws ApiError only when no
 * response arrived (unreachable, timeout, cancelled).
 */
const ACCOUNT_CODES = new Set(['account_pending', 'account_rejected', 'account_suspended'])
const PUBLIC_PATHS = new Set([
  '/auth/login',
  '/auth/register',
  '/auth/mfa/verify',
  '/auth/mfa/enroll/start',
  '/auth/mfa/enroll/confirm',
])
// A wrong password or code typed into a form is an answer to that form, not a lost session.
const FORM_ANSWER_CODES = new Set(['invalid_credentials', 'invalid_mfa_code'])

/**
 * The session is gone or the account was blocked while the app was open.
 * Sign-in and registration answer 401/403 as part of normal use, so they are excluded.
 */
export function sessionProblemCode(path, status, body) {
  if (PUBLIC_PATHS.has(path)) return null
  if (status === 401) return body && FORM_ANSWER_CODES.has(body.error_code) ? null : 'not_authenticated'
  if (status === 403 && body && ACCOUNT_CODES.has(body.error_code)) return body.error_code
  return null
}

export function createClient({
  baseUrl = '/api',
  fetchImpl = (...args) => fetch(...args),
  timeoutMs = 30000,
  getCsrfToken = () => null,
  onSessionProblem = () => {},
} = {}) {
  const root = baseUrl.replace(/\/+$/, '')

  function buildUrl(path, query) {
    const params = new URLSearchParams()
    for (const [key, value] of Object.entries(query ?? {})) {
      if (value !== undefined && value !== null) params.set(key, String(value))
    }
    const qs = params.toString()
    return `${root}${path}${qs ? `?${qs}` : ''}`
  }

  async function request(path, { method = 'GET', query, json, signal, timeout = timeoutMs } = {}) {
    const controller = new AbortController()
    let timedOut = false
    const timer = setTimeout(() => {
      timedOut = true
      controller.abort()
    }, timeout)
    const forwardAbort = () => controller.abort()
    if (signal) {
      if (signal.aborted) controller.abort()
      else signal.addEventListener('abort', forwardAbort, { once: true })
    }

    try {
      const headers = { Accept: 'application/json' }
      if (json !== undefined) headers['Content-Type'] = 'application/json'
      // The session cookie is HttpOnly (JavaScript cannot read it). Every
      // state-changing request also proves it came from this app with a CSRF token.
      const csrf = method === 'GET' ? null : getCsrfToken()
      if (csrf) headers['X-CSRF-Token'] = csrf

      let response
      try {
        response = await fetchImpl(buildUrl(path, query), {
          method,
          headers,
          body: json !== undefined ? JSON.stringify(json) : undefined,
          credentials: 'same-origin',
          signal: controller.signal,
        })
      } catch (error) {
        if (timedOut) {
          throw new ApiError({ kind: 'timeout', message: 'The server took too long to respond.' })
        }
        if (signal?.aborted || error?.name === 'AbortError') {
          throw new ApiError({ kind: 'aborted', message: 'Request cancelled.' })
        }
        throw new ApiError({ kind: 'unreachable', message: UNREACHABLE_MESSAGE })
      }

      const body = await readJson(response)
      const problem = sessionProblemCode(path, response.status, body)
      if (problem) onSessionProblem(problem)
      return { status: response.status, ok: response.ok, body }
    } finally {
      clearTimeout(timer)
      signal?.removeEventListener('abort', forwardAbort)
    }
  }

  return { request, buildUrl, baseUrl: root, getCsrfToken }
}
