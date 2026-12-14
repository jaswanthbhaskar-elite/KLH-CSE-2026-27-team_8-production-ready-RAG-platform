import assert from 'node:assert/strict'
import test from 'node:test'

import { createConversationsApi, normalizeConversation, normalizeMessage, normalizeSummary } from '../src/api/conversations.js'
import { createQueryApi } from '../src/api/query.js'
import { normalizeQueryResult } from '../src/api/errors.js'
import { historyErrorText, mergeList, questionCount } from '../src/utils/history.js'
import { fakeFetch, fakeResponse } from './helpers.js'
import { createClient } from '../src/api/client.js'
import { closeRenderer, render } from './render.js'
import { MemoryRouter } from 'react-router-dom'

const ID = '11111111-1111-4111-8111-111111111111'

function api(handler) {
  const fetchImpl = fakeFetch(handler)
  return { fetchImpl, api: createConversationsApi(createClient({ baseUrl: '/api', fetchImpl, getCsrfToken: () => 'csrf' })) }
}

test('summary and message normalisation keep only what the server sent', () => {
  const s = normalizeSummary({ conversation_id: ID, title: 'T', title_source: 'user', message_count: 4, updated_at: 'x' })
  assert.deepEqual([s.id, s.title, s.titleSource, s.messageCount, s.loaded], [ID, 'T', 'user', 4, false])
  assert.equal(normalizeSummary({}).title, 'New chat')
  const answered = normalizeMessage({ message_id: 'm', role: 'assistant', status: 'answered', content: 'A', citations: [{ document_id: 'd', filename: 'f.txt', chunk_id: 'c', score: 0.5, excerpt: 'e' }], trace_id: 't', model: 'm1' })
  assert.equal(answered.response.answer, 'A')
  assert.equal(answered.response.citations.length, 1)
  assert.equal(answered.state, 'done')
  const refused = normalizeMessage({ message_id: 'm', role: 'assistant', status: 'refused', content: 'No access', citations: [{ document_id: 'd' }] })
  assert.equal(refused.response.answer, null)
  assert.equal(refused.response.reason, 'No access')
  assert.deepEqual(refused.response.citations, [])
  const hidden = normalizeMessage({ message_id: 'm', role: 'assistant', status: 'answered', redacted: true, content: 'Hidden', citations: [] })
  assert.equal(hidden.response.status, 'refused')
  assert.equal(hidden.response.answer, null)
  const full = normalizeConversation({ conversation_id: ID, title: 'T', messages: [{ message_id: 'u', role: 'user', content: 'Q', purpose: 'academic', scopes: ['course_materials'] }] })
  assert.equal(full.loaded, true)
  assert.deepEqual(full.messages[0].scopes, ['course_materials'])
})

test('conversations API: paths, methods, CSRF-bearing writes and errors', async () => {
  const { api: a, fetchImpl } = api((url, init) => {
    if (init.method === 'DELETE' && url.endsWith('/conversations')) return fakeResponse(200, { deleted: 3 })
    if (init.method === 'DELETE') return fakeResponse(404, { status: 'refused', error_code: 'conversation_not_found', reason: 'No conversation of yours was found for that ID.' })
    if (init.method === 'POST') return fakeResponse(201, { conversation: { conversation_id: ID, title: 'New chat' } })
    if (init.method === 'PATCH') return fakeResponse(200, { conversation: { conversation_id: ID, title: JSON.parse(init.body).title, title_source: 'user' } })
    return fakeResponse(200, { conversations: [{ conversation_id: ID, title: 'x' }], total: 1 })
  })
  assert.equal((await a.list({ q: ' tuition ' })).items.length, 1)
  assert.match(fetchImpl.calls[0].url, /q=tuition/)
  assert.equal((await a.create()).loaded, true)
  assert.equal((await a.rename({ id: ID, title: 'Mine' })).title, 'Mine')
  assert.equal(await a.removeAll(), 3)
  await assert.rejects(a.remove({ id: ID }), (error) => error.status === 404 && error.code === 'conversation_not_found')
  for (const call of fetchImpl.calls.filter((c) => c.init.method !== 'GET')) {
    assert.ok(JSON.stringify(call.init.headers).toLowerCase().includes('csrf'))
  }
})

test('query API sends conversation_id only when there is one; conversation errors become a refused answer', async () => {
  const fetchImpl = fakeFetch(() => fakeResponse(200, { status: 'answered', answer: 'A', citations: [], trace_id: 't', model: 'm' }))
  const q = createQueryApi(createClient({ baseUrl: '/api', fetchImpl }))
  await q.ask({ question: 'Q?', purpose: 'general', scopes: ['course_materials'] })
  await q.ask({ question: 'Q?', purpose: 'general', scopes: ['course_materials'], conversationId: ID })
  assert.equal('conversation_id' in JSON.parse(fetchImpl.calls[0].init.body), false)
  assert.equal(JSON.parse(fetchImpl.calls[1].init.body).conversation_id, ID)
  const full = normalizeQueryResult({ status: 409, body: { status: 'refused', answer: null, citations: [], refusal_reason: 'This conversation is full.', error_code: 'conversation_full', model: null, trace_id: 't' } })
  assert.equal(full.status, 'refused')
  assert.equal(full.reason, 'This conversation is full.')
})

test('mergeList keeps loaded messages and unsaved-yet conversations, and orders newest first', () => {
  const loaded = { id: 'a', title: 'old', loaded: true, messages: [{ role: 'user' }], updatedAt: '2026-01-02', messageCount: 0 }
  const justAsked = { id: 'b', title: 'fresh', loaded: true, messages: [{ role: 'user' }], updatedAt: '2026-01-05', messageCount: 0 }
  const merged = mergeList([loaded, justAsked], [{ id: 'a', title: 'renamed', loaded: false, messages: [], updatedAt: '2026-01-03', messageCount: 2 }, { id: 'c', title: 'c', loaded: false, messages: [], updatedAt: '2026-01-01', messageCount: 2 }])
  assert.deepEqual(merged.map((m) => m.id), ['b', 'a', 'c'])
  assert.equal(merged[1].title, 'renamed')
  assert.equal(merged[1].messages.length, 1)
})

test('questionCount and error text', () => {
  assert.equal(questionCount({ loaded: false, messages: [], messageCount: 5 }), 2)
  assert.equal(questionCount({ loaded: true, messages: [{ role: 'user' }, { role: 'assistant' }], messageCount: 2 }), 1)
  assert.equal(historyErrorText(null, 'fallback'), 'fallback')
  assert.equal(historyErrorText({ message: 'boom' }, 'fallback'), 'boom')
})

test('history list renders loading, error, empty, no-match and list states', async () => {
  const h = async (props, children) => render('/src/components/layout/ChatHistory.jsx', { ...props, children }, 'HistoryBody')
  assert.match(await h({ state: 'loading' }), /Loading chats/)
  const err = await h({ state: 'error', error: 'Could not reach the server.' })
  assert.match(err, /role="alert"/)
  assert.match(err, /Could not reach the server\./)
  assert.match(err, /Try again/)
  assert.match(await h({ state: 'empty' }), /No chats yet/)
  assert.match(await h({ state: 'no-match', query: 'fees' }), /No chats match/)
})

test('history row renders open link, rename and delete controls, and the rename form', async () => {
  const conversation = { id: ID, title: 'Attendance rules' }
  const wrap = async (props) => {
    const { createElement } = await import('react')
    const { renderToStaticMarkup } = await import('react-dom/server')
    const { load } = await import('./render.js')
    const mod = await load('/src/components/layout/ChatHistory.jsx')
    return renderToStaticMarkup(createElement(MemoryRouter, null, createElement(mod.HistoryRow, props)))
  }
  const row = await wrap({ conversation, active: true, editing: false })
  assert.match(row, new RegExp(`href="/c/${ID}"`))
  assert.match(row, /Rename chat: Attendance rules/)
  assert.match(row, /Delete chat: Attendance rules/)
  assert.match(row, /history__item--active/)
  const editing = await wrap({ conversation, editing: true })
  assert.match(editing, /aria-label="Chat name"/)
  assert.match(editing, /Save name/)
})

test.after(closeRenderer)
