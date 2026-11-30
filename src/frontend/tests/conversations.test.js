import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  appendMessages,
  clearStoredConversations,
  createConversation,
  createPendingAssistantMessage,
  createUserMessage,
  DEFAULT_TITLE,
  loadConversations,
  MAX_CONVERSATIONS,
  MAX_MESSAGES,
  patchMessage,
  saveConversations,
  STORAGE_PREFIX,
  titleFromQuestion,
} from '../src/utils/conversations.js'
import { MemoryStorage } from './helpers.js'

test('title comes from the first question and is shortened at a word', () => {
  assert.equal(titleFromQuestion('  When is the tuition   fee deadline? '), 'When is the tuition fee deadline?')
  const long = titleFromQuestion('What are the detailed examination hall rules for students who arrive late to a paper?')
  assert.ok(long.endsWith('...'))
  assert.ok(long.length <= 52)
  assert.equal(titleFromQuestion(''), DEFAULT_TITLE)
  assert.equal(titleFromQuestion(null), DEFAULT_TITLE)
})

test('the first question names the conversation, later ones do not rename it', () => {
  let conversation = createConversation('2026-11-16T10:00:00Z', 'c1')
  const q1 = createUserMessage({ content: 'First question here', purpose: 'academic', scopes: ['course_materials'] }, 't', 'm1')
  conversation = appendMessages(conversation, [q1, createPendingAssistantMessage('t', 'm2')], '2026-11-16T10:01:00Z')
  assert.equal(conversation.title, 'First question here')
  const q2 = createUserMessage({ content: 'Second question', purpose: 'academic', scopes: ['course_materials'] }, 't', 'm3')
  conversation = appendMessages(conversation, [q2], '2026-11-16T10:02:00Z')
  assert.equal(conversation.title, 'First question here')
  assert.equal(conversation.messages.length, 3)
  assert.equal(conversation.updatedAt, '2026-11-16T10:02:00Z')
})

test('user messages copy the scope list', () => {
  const scopes = ['course_materials']
  const message = createUserMessage({ content: 'q', purpose: 'general', scopes })
  scopes.push('research_documents')
  assert.deepEqual(message.scopes, ['course_materials'])
})

test('patchMessage changes only the targeted message', () => {
  let conversation = createConversation('t', 'c1')
  conversation = appendMessages(conversation, [
    createUserMessage({ content: 'q', purpose: 'general', scopes: ['course_materials'] }, 't', 'u1'),
    createPendingAssistantMessage('t', 'a1'),
  ])
  const patched = patchMessage(conversation, 'a1', { state: 'done' })
  assert.equal(patched.messages[1].state, 'done')
  assert.equal(patched.messages[0].content, 'q')
  assert.equal(conversation.messages[1].state, 'pending') // original untouched
})

test('message list is capped', () => {
  let conversation = createConversation('t', 'c1')
  const many = Array.from({ length: MAX_MESSAGES + 20 }, (_, i) =>
    createUserMessage({ content: `q${i}`, purpose: 'general', scopes: ['course_materials'] }, 't', `m${i}`),
  )
  conversation = appendMessages(conversation, many)
  assert.equal(conversation.messages.length, MAX_MESSAGES)
  assert.equal(conversation.messages.at(-1).content, `q${MAX_MESSAGES + 19}`)
})

test('history is stored per user and never shared between identities', () => {
  const storage = new MemoryStorage()
  const admin = [{ ...createConversation('2026-11-16T10:00:00Z', 'admin-c'), title: 'Budget committee question' }]
  assert.equal(saveConversations(storage, 'admin001', admin), true)
  assert.deepEqual(loadConversations(storage, 'student001'), [])
  assert.equal(loadConversations(storage, 'admin001')[0].title, 'Budget committee question')
})

test('loading ignores damaged storage', () => {
  const storage = new MemoryStorage()
  storage.setItem(`${STORAGE_PREFIX}student001`, '{not json')
  assert.deepEqual(loadConversations(storage, 'student001'), [])
  storage.setItem(`${STORAGE_PREFIX}student001`, '{"a":1}')
  assert.deepEqual(loadConversations(storage, 'student001'), [])
  storage.setItem(`${STORAGE_PREFIX}student001`, JSON.stringify([{ id: 1 }, null, 'x', createConversation('t', 'ok')]))
  assert.deepEqual(loadConversations(storage, 'student001').map((c) => c.id), ['ok'])
})

test('a request that was running when the tab closed is shown as interrupted', () => {
  const storage = new MemoryStorage()
  let conversation = createConversation('t', 'c1')
  conversation = appendMessages(conversation, [
    createUserMessage({ content: 'q', purpose: 'general', scopes: ['course_materials'] }, 't', 'u1'),
    createPendingAssistantMessage('t', 'a1'),
  ])
  saveConversations(storage, 'student001', [conversation])
  const assistant = loadConversations(storage, 'student001')[0].messages[1]
  assert.equal(assistant.state, 'error')
  assert.equal(assistant.error.kind, 'aborted')
})

test('saving keeps the newest conversations only', () => {
  const storage = new MemoryStorage()
  const all = Array.from({ length: MAX_CONVERSATIONS + 5 }, (_, i) =>
    createConversation(`2026-11-16T10:${String(i).padStart(2, '0')}:00Z`, `c${i}`),
  )
  saveConversations(storage, 'student001', all)
  const loaded = loadConversations(storage, 'student001')
  assert.equal(loaded.length, MAX_CONVERSATIONS)
  assert.equal(loaded[0].id, `c${MAX_CONVERSATIONS + 4}`)
})

test('storage that throws never breaks the app', () => {
  const broken = {
    getItem() { throw new Error('denied') },
    setItem() { throw new Error('quota') },
    removeItem() { throw new Error('denied') },
    key() { throw new Error('denied') },
    length: 3,
  }
  assert.deepEqual(loadConversations(broken, 'x'), [])
  assert.equal(saveConversations(broken, 'x', []), false)
  assert.equal(clearStoredConversations(broken), false)
})

test('clearing removes every stored conversation list but nothing else', () => {
  const storage = new MemoryStorage()
  saveConversations(storage, 'student001', [createConversation('t', 'a')])
  saveConversations(storage, 'admin001', [createConversation('t', 'b')])
  storage.setItem('unrelated', 'keep me')
  clearStoredConversations(storage)
  assert.deepEqual(loadConversations(storage, 'student001'), [])
  assert.deepEqual(loadConversations(storage, 'admin001'), [])
  assert.equal(storage.getItem('unrelated'), 'keep me')
})
