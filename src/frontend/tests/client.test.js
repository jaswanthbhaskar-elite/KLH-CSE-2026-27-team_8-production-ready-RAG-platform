import assert from 'node:assert/strict'
import { test } from 'node:test'

import { createClient } from '../src/api/client.js'
import { createDocumentsApi } from '../src/api/documents.js'
import { createQueryApi } from '../src/api/query.js'
import { fakeFetch, fakeResponse } from './helpers.js'

test('builds URLs under the base path and skips empty query values', () => {
  const client = createClient({ baseUrl: '/api/', fetchImpl: fakeFetch(() => fakeResponse(200, {})) })
  assert.equal(client.buildUrl('/documents', { user_id: 'admin001', x: undefined, y: null }), '/api/documents?user_id=admin001')
  assert.equal(client.buildUrl('/health'), '/api/health')
})

test('returns status and parsed body for any HTTP status', async () => {
  const client = createClient({ fetchImpl: fakeFetch(() => fakeResponse(403, { error_code: 'not_admin' })) })
  const result = await client.request('/documents', { query: { user_id: 'student001' } })
  assert.deepEqual(result, { status: 403, ok: false, body: { error_code: 'not_admin' } })
})

test('non-JSON bodies become null', async () => {
  const client = createClient({ fetchImpl: fakeFetch(() => fakeResponse(500, '<html>proxy error</html>')) })
  assert.equal((await client.request('/x')).body, null)
})

test('sends JSON with the right headers', async () => {
  const fetchImpl = fakeFetch(() => fakeResponse(200, {}))
  await createClient({ fetchImpl }).request('/query', { method: 'POST', json: { a: 1 } })
  const { init } = fetchImpl.calls[0]
  assert.equal(init.method, 'POST')
  assert.equal(init.body, '{"a":1}')
  assert.equal(init.headers['Content-Type'], 'application/json')
})

test('network failure throws an unreachable ApiError', async () => {
  const client = createClient({
    fetchImpl: async () => {
      throw new TypeError('Failed to fetch')
    },
  })
  await assert.rejects(client.request('/x'), (error) => error.kind === 'unreachable')
})

test('timeout throws a timeout ApiError', async () => {
  const fetchImpl = (url, init) =>
    new Promise((resolve, reject) => {
      init.signal.addEventListener('abort', () => reject(Object.assign(new Error('aborted'), { name: 'AbortError' })))
    })
  const client = createClient({ fetchImpl })
  await assert.rejects(client.request('/x', { timeout: 20 }), (error) => error.kind === 'timeout')
})

test('caller cancellation throws an aborted ApiError', async () => {
  const fetchImpl = (url, init) =>
    new Promise((resolve, reject) => {
      init.signal.addEventListener('abort', () => reject(Object.assign(new Error('aborted'), { name: 'AbortError' })))
    })
  const controller = new AbortController()
  const pending = createClient({ fetchImpl }).request('/x', { signal: controller.signal })
  controller.abort()
  await assert.rejects(pending, (error) => error.kind === 'aborted')
})

test('query api sends the exact backend request fields', async () => {
  const fetchImpl = fakeFetch(() =>
    fakeResponse(200, {
      status: 'needs_review',
      answer: null,
      citations: [],
      refusal_reason: 'x',
      trace_id: 'abc',
    }),
  )
  const api = createQueryApi(createClient({ fetchImpl }))
  const result = await api.ask({ question: 'When is the deadline?', purpose: 'academic', scopes: ['course_materials'] })
  assert.equal(result.status, 'needs_review')
  const { url, init } = fetchImpl.calls[0]
  assert.equal(url, '/api/query')
  assert.deepEqual(JSON.parse(init.body), {
    question: 'When is the deadline?',
    purpose: 'academic',
    knowledge_scope: ['course_materials'],
  })
})

test('documents api sends no user_id (the session identifies the user) and encodes the id', async () => {
  const fetchImpl = fakeFetch(() => fakeResponse(200, { documents: [], total: 0, trace_id: 't' }))
  const api = createDocumentsApi(createClient({ fetchImpl }))
  await api.list()
  assert.equal(fetchImpl.calls[0].url, '/api/documents')
  await api.get({ documentId: 'a/b c' }).catch(() => {})
  assert.equal(fetchImpl.calls[1].url, '/api/documents/a%2Fb%20c')
  await api.remove({ documentId: 'id-1' }).catch(() => {})
  assert.equal(fetchImpl.calls[2].init.method, 'DELETE')
})

test('documents api throws the structured error for 403', async () => {
  const body = { status: 'refused', error_code: 'not_admin', reason: "Role 'student' is not permitted to manage documents.", trace_id: 'abc' }
  const api = createDocumentsApi(createClient({ fetchImpl: fakeFetch(() => fakeResponse(403, body)) }))
  await assert.rejects(api.list(), (error) => {
    return error.kind === 'http' && error.status === 403 && error.code === 'not_admin' && error.traceId === 'abc'
  })
})

// ---------- sessions ----------

import { createAdminApi } from '../src/api/admin.js'
import { createAuthApi } from '../src/api/auth.js'
import { sessionProblemCode } from '../src/api/client.js'

test('state-changing requests send the CSRF token and cookies are same-origin; GET sends no token', async () => {
  const fetchImpl = fakeFetch(() => fakeResponse(200, {}))
  const client = createClient({ fetchImpl, getCsrfToken: () => 'tok-123' })
  await client.request('/x', { method: 'POST', json: {} })
  await client.request('/x')
  assert.equal(fetchImpl.calls[0].init.headers['X-CSRF-Token'], 'tok-123')
  assert.equal(fetchImpl.calls[0].init.credentials, 'same-origin')
  assert.equal(fetchImpl.calls[1].init.headers['X-CSRF-Token'], undefined)
})

test('no CSRF header is sent when there is no token', async () => {
  const fetchImpl = fakeFetch(() => fakeResponse(200, {}))
  await createClient({ fetchImpl }).request('/x', { method: 'DELETE' })
  assert.equal(fetchImpl.calls[0].init.headers['X-CSRF-Token'], undefined)
})

test('session problems: 401 and blocked accounts are reported, sign-in failures are not', () => {
  assert.equal(sessionProblemCode('/documents', 401, {}), 'not_authenticated')
  assert.equal(sessionProblemCode('/query', 403, { error_code: 'account_suspended' }), 'account_suspended')
  assert.equal(sessionProblemCode('/documents', 403, { error_code: 'not_admin' }), null)
  assert.equal(sessionProblemCode('/documents', 403, { error_code: 'csrf_failed' }), null)
  assert.equal(sessionProblemCode('/auth/login', 401, {}), null)
  assert.equal(sessionProblemCode('/auth/register', 409, {}), null)
  assert.equal(sessionProblemCode('/documents', 200, {}), null)
})

test('client calls onSessionProblem when the server rejects the session', async () => {
  const seen = []
  const client = createClient({
    fetchImpl: fakeFetch(() => fakeResponse(401, { status: 'refused', error_code: 'not_authenticated', reason: 'x', trace_id: 't' })),
    onSessionProblem: (code) => seen.push(code),
  })
  await client.request('/documents')
  assert.deepEqual(seen, ['not_authenticated'])
})

test('auth api: login sends only email and password; me resolves null on 401', async () => {
  const fetchImpl = fakeFetch((url) =>
    url.endsWith('/auth/me')
      ? fakeResponse(401, { status: 'refused', error_code: 'not_authenticated', reason: 'x', trace_id: 't' })
      : fakeResponse(200, { user: { role: 'student' }, csrf_token: 'c', expires_at: 'x', trace_id: 't' }),
  )
  const api = createAuthApi(createClient({ fetchImpl }))
  await api.login({ email: 'a@klh.edu.in', password: 'pw' })
  assert.deepEqual(JSON.parse(fetchImpl.calls[0].init.body), { email: 'a@klh.edu.in', password: 'pw' })
  assert.equal(await api.me(), null)
})

test('auth api: registration sends only the allowed fields', async () => {
  const fetchImpl = fakeFetch(() => fakeResponse(201, { status: 'pending', user: {}, trace_id: 't' }))
  await createAuthApi(createClient({ fetchImpl })).register({ fullName: 'A B', email: 'a@klh.edu.in', password: 'pw', requestedRole: 'researcher' })
  assert.deepEqual(JSON.parse(fetchImpl.calls[0].init.body), {
    full_name: 'A B', email: 'a@klh.edu.in', password: 'pw', requested_role: 'researcher',
  })
})

test('auth api: pending accounts surface the backend error code', async () => {
  const body = { status: 'refused', error_code: 'account_pending', reason: 'Waiting.', trace_id: 't' }
  const api = createAuthApi(createClient({ fetchImpl: fakeFetch(() => fakeResponse(403, body)) }))
  await assert.rejects(api.login({ email: 'a@klh.edu.in', password: 'pw' }), (e) => e.code === 'account_pending' && e.status === 403)
})

test('admin api: decisions post to the right path and reject unknown actions', async () => {
  const fetchImpl = fakeFetch(() => fakeResponse(200, { user: {}, trace_id: 't' }))
  const api = createAdminApi(createClient({ fetchImpl }))
  await api.decideUser({ userId: 'u/1', action: 'reject', reason: 'No' })
  assert.equal(fetchImpl.calls[0].url, '/api/admin/users/u%2F1/reject')
  assert.deepEqual(JSON.parse(fetchImpl.calls[0].init.body), { reason: 'No' })
  assert.throws(() => api.decideUser({ userId: 'u', action: 'promote' }))
})

test('query results keep errorCode and model, and 401 becomes a refused result with no citations', async () => {
  const answered = createQueryApi(
    createClient({ fetchImpl: fakeFetch(() => fakeResponse(200, { status: 'answered', answer: 'Yes [1]', citations: [], refusal_reason: null, error_code: null, model: 'llama3.2:3b', trace_id: 't' })) }),
  )
  const result = await answered.ask({ question: 'q', purpose: 'academic', scopes: ['course_materials'] })
  assert.equal(result.model, 'llama3.2:3b')
  assert.equal(result.answer, 'Yes [1]')

  const denied = createQueryApi(
    createClient({ fetchImpl: fakeFetch(() => fakeResponse(401, { status: 'refused', error_code: 'not_authenticated', reason: 'Sign in to continue.', trace_id: 't' })) }),
  )
  const refused = await denied.ask({ question: 'q', purpose: 'academic', scopes: [] })
  assert.equal(refused.status, 'refused')
  assert.equal(refused.errorCode, 'not_authenticated')
  assert.deepEqual(refused.citations, [])
})
