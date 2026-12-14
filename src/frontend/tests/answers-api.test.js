import assert from 'node:assert/strict'
import { test } from 'node:test'

import { createAnswersApi, normalizeSaved } from '../src/api/answers.js'
import { createAdminApi } from '../src/api/admin.js'
import { createClient } from '../src/api/client.js'
import { fakeFetch, fakeResponse } from './helpers.js'

const ID = '0db5df42-6c11-47ef-86ae-be625112c725'

function apiWith(handler) {
  const fetchImpl = fakeFetch(handler)
  const client = createClient({ baseUrl: '/api', fetchImpl, getCsrfToken: () => 'csrf-1' })
  return { fetchImpl, answers: createAnswersApi(client), admin: createAdminApi(client) }
}

const SAVED = {
  trace_id: ID, question: 'What is the minimum attendance?', purpose: 'academic', answer: 'It is 75 percent.',
  citations: [{ document_id: 'd1', filename: 'policy.txt', chunk_id: 'c1', page_number: null, score: 0.8, excerpt: 'Every student...' }],
  model: 'llama3.2:3b', answered_at: '2026-11-30T03:00:00+00:00', saved_at: '2026-11-30T03:05:00+00:00',
}

test('save sends only the answer id (never content) with the CSRF header, and returns the server copy', async () => {
  const { fetchImpl, answers } = apiWith(() => fakeResponse(200, { saved: true, answer: SAVED }))
  const saved = await answers.save({ traceId: ID })
  const call = fetchImpl.calls[0]
  assert.equal(call.url, `/api/answers/${ID}/save`)
  assert.equal(call.init.method, 'POST')
  assert.equal(call.init.headers['X-CSRF-Token'], 'csrf-1')
  assert.equal(call.init.body, '{}')
  assert.equal(saved.question, SAVED.question)
  assert.equal(saved.citations[0].filename, 'policy.txt')
})

test('unsave and clearFeedback use DELETE on the right paths', async () => {
  const { fetchImpl, answers } = apiWith(() => fakeResponse(200, { saved: false }))
  await answers.unsave({ traceId: ID })
  await answers.clearFeedback({ traceId: ID })
  assert.deepEqual(fetchImpl.calls.map((c) => [c.init.method, c.url]), [
    ['DELETE', `/api/answers/${ID}/save`],
    ['DELETE', `/api/answers/${ID}/feedback`],
  ])
})

test('listSaved normalises rows and tolerates a malformed body', async () => {
  const good = apiWith(() => fakeResponse(200, { answers: [SAVED], total: 1 }))
  const items = await good.answers.listSaved()
  assert.equal(items.length, 1)
  assert.equal(items[0].traceId, ID)
  assert.equal(items[0].savedAt, SAVED.saved_at)
  const odd = apiWith(() => fakeResponse(200, { answers: 'nope' }))
  assert.deepEqual(await odd.answers.listSaved(), [])
})

test('normalizeSaved invents nothing when fields are missing', () => {
  const row = normalizeSaved({ trace_id: ID })
  assert.deepEqual(row, { traceId: ID, question: '', purpose: null, answer: '', citations: [], model: null, answeredAt: null, savedAt: null })
})

test('feedback: rating is validated, the note is trimmed and omitted when empty', async () => {
  const { fetchImpl, answers } = apiWith((url, init) => fakeResponse(200, { feedback: { ...JSON.parse(init.body), comment: JSON.parse(init.body).comment ?? null } }))
  await assert.rejects(() => answers.setFeedback({ traceId: ID, rating: 'meh' }), /Unknown rating/)
  assert.equal(fetchImpl.calls.length, 0)
  const withNote = await answers.setFeedback({ traceId: ID, rating: 'down', comment: '  missed the exception  ' })
  assert.deepEqual(withNote, { rating: 'down', comment: 'missed the exception' })
  assert.equal(fetchImpl.calls[0].init.method, 'PUT')
  assert.deepEqual(JSON.parse(fetchImpl.calls[0].init.body), { rating: 'down', comment: 'missed the exception' })
  await answers.setFeedback({ traceId: ID, rating: 'up', comment: '   ' })
  assert.deepEqual(JSON.parse(fetchImpl.calls[1].init.body), { rating: 'up' })
})

test('a 404 for someone else’s answer becomes a readable error and never a success', async () => {
  const { answers } = apiWith(() => fakeResponse(404, { status: 'refused', error_code: 'answer_not_found', reason: 'No answer of yours was found for that ID.', trace_id: 't' }))
  await assert.rejects(() => answers.save({ traceId: ID }), (e) => e.code === 'answer_not_found' && /No answer of yours/.test(e.message))
})

test('states asks for a de-duplicated, capped list and skips the call when empty', async () => {
  const { fetchImpl, answers } = apiWith(() => fakeResponse(200, { states: { [ID]: { saved: true, rating: 'up', comment: null } } }))
  assert.deepEqual(await answers.states({ traceIds: [] }), {})
  assert.equal(fetchImpl.calls.length, 0)
  const many = Array.from({ length: 80 }, (_, i) => `id-${i}`)
  const out = await answers.states({ traceIds: [ID, ID, ...many] })
  assert.equal(out[ID].rating, 'up')
  const ids = new URL(fetchImpl.calls[0].url, 'http://x').searchParams.get('ids').split(',')
  assert.equal(ids.length, 50)
  assert.equal(new Set(ids).size, 50)
})

test('analytics calls the four admin-only endpoints and rejects unknown sections', async () => {
  const { fetchImpl, admin } = apiWith(() => fakeResponse(200, { total_queries: 0 }))
  for (const section of ['knowledge', 'queries', 'feedback', 'usage']) await admin.analytics({ section })
  assert.deepEqual(fetchImpl.calls.map((c) => c.url), ['knowledge', 'queries', 'feedback', 'usage'].map((s) => `/api/admin/analytics/${s}`))
  assert.throws(() => admin.analytics({ section: 'users' }), /Unknown analytics section/)
})

test('analytics 403 for a non-admin surfaces the server message', async () => {
  const { admin } = apiWith(() => fakeResponse(403, { status: 'refused', error_code: 'not_admin', reason: "Role 'student' is not permitted to do this.", trace_id: 't' }))
  await assert.rejects(() => admin.analytics({ section: 'queries' }), (e) => e.status === 403 && e.code === 'not_admin')
})
