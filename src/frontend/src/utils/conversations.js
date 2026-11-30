// Conversation data helpers (pure functions, no React).
//
// The backend has no conversation or history API, so history lives only in
// this browser tab. It is stored in sessionStorage (cleared when the tab closes,
// not shared between tabs) and kept SEPARATELY PER USER ID, so switching to a
// lower-privileged identity never reveals sources that a higher one retrieved.

export const STORAGE_PREFIX = 'rag.conversations.v1.'
export const MAX_CONVERSATIONS = 30
export const MAX_MESSAGES = 100
export const DEFAULT_TITLE = 'New conversation'

export function newId() {
  const cryptoApi = globalThis.crypto
  if (cryptoApi && typeof cryptoApi.randomUUID === 'function') return cryptoApi.randomUUID()
  return `id-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
}

export function createConversation(now = new Date().toISOString(), id = newId()) {
  return { id, title: DEFAULT_TITLE, createdAt: now, updatedAt: now, messages: [] }
}

export function titleFromQuestion(question, limit = 48) {
  const text = String(question ?? '').replace(/\s+/g, ' ').trim()
  if (!text) return DEFAULT_TITLE
  if (text.length <= limit) return text
  const cut = text.slice(0, limit)
  const lastSpace = cut.lastIndexOf(' ')
  return `${(lastSpace > limit * 0.6 ? cut.slice(0, lastSpace) : cut).trimEnd()}...`
}

export function createUserMessage({ content, purpose, scopes }, now = new Date().toISOString(), id = newId()) {
  return { id, role: 'user', content, purpose, scopes: [...scopes], createdAt: now }
}

export function createPendingAssistantMessage(now = new Date().toISOString(), id = newId()) {
  return { id, role: 'assistant', state: 'pending', createdAt: now }
}

export function appendMessages(conversation, messages, now = new Date().toISOString()) {
  const isFirstQuestion = conversation.messages.length === 0
  const firstUser = messages.find((message) => message.role === 'user')
  return {
    ...conversation,
    title: isFirstQuestion && firstUser ? titleFromQuestion(firstUser.content) : conversation.title,
    updatedAt: now,
    messages: [...conversation.messages, ...messages].slice(-MAX_MESSAGES),
  }
}

export function patchMessage(conversation, messageId, patch, now = new Date().toISOString()) {
  return {
    ...conversation,
    updatedAt: now,
    messages: conversation.messages.map((message) =>
      message.id === messageId ? { ...message, ...patch } : message,
    ),
  }
}

export function pruneConversations(conversations) {
  return [...conversations]
    .sort((a, b) => String(b.updatedAt).localeCompare(String(a.updatedAt)))
    .slice(0, MAX_CONVERSATIONS)
}

function storageKey(userId) {
  return `${STORAGE_PREFIX}${userId}`
}

function isValidMessage(message) {
  return (
    message &&
    typeof message === 'object' &&
    typeof message.id === 'string' &&
    (message.role === 'user' || message.role === 'assistant')
  )
}

function isValidConversation(conversation) {
  return (
    conversation &&
    typeof conversation === 'object' &&
    typeof conversation.id === 'string' &&
    typeof conversation.title === 'string' &&
    Array.isArray(conversation.messages) &&
    conversation.messages.every(isValidMessage)
  )
}

/** A request that was running when the tab was closed can never finish. */
function settleInterrupted(conversation) {
  return {
    ...conversation,
    messages: conversation.messages.map((message) =>
      message.role === 'assistant' && message.state === 'pending'
        ? {
            ...message,
            state: 'error',
            error: { kind: 'aborted', message: 'This request was interrupted before it finished.' },
          }
        : message,
    ),
  }
}

export function loadConversations(storage, userId) {
  try {
    const raw = storage.getItem(storageKey(userId))
    if (!raw) return []
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return pruneConversations(parsed.filter(isValidConversation).map(settleInterrupted))
  } catch {
    return []
  }
}

export function saveConversations(storage, userId, conversations) {
  try {
    storage.setItem(storageKey(userId), JSON.stringify(pruneConversations(conversations)))
    return true
  } catch {
    return false
  }
}

export function clearStoredConversations(storage) {
  try {
    const keys = []
    for (let index = 0; index < storage.length; index += 1) {
      const key = storage.key(index)
      if (key && key.startsWith(STORAGE_PREFIX)) keys.push(key)
    }
    keys.forEach((key) => storage.removeItem(key))
    return true
  } catch {
    return false
  }
}
