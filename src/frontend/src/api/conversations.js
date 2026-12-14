import { ApiError, documentsError, normalizeCitations } from './errors.js'

function body(result) {
  if (!result.ok) throw documentsError(result.status, result.body)
  if (result.body === null || typeof result.body !== 'object') {
    throw new ApiError({ kind: 'unexpected', message: `The server sent an unexpected response (HTTP ${result.status}).`, status: result.status })
  }
  return result.body
}

/** A conversation row from the list, without messages. Nothing is filled in. */
export function normalizeSummary(item) {
  return {
    id: String(item?.conversation_id ?? ''),
    title: typeof item?.title === 'string' && item.title ? item.title : 'New chat',
    titleSource: item?.title_source === 'user' ? 'user' : 'auto',
    messageCount: Number.isFinite(item?.message_count) ? item.message_count : 0,
    createdAt: item?.created_at ?? null,
    updatedAt: item?.updated_at ?? null,
    matched: item?.matched === 'title' || item?.matched === 'message' ? item.matched : null,
    messages: [],
    loaded: false,
  }
}

/** One stored message becomes the message shape the chat renders (the same as one that was just asked live). */
export function normalizeMessage(item) {
  const base = { id: String(item?.message_id ?? ''), createdAt: item?.created_at ?? null }
  if (item?.role === 'user') {
    return {
      ...base,
      role: 'user',
      content: typeof item.content === 'string' ? item.content : '',
      purpose: typeof item.purpose === 'string' ? item.purpose : 'general',
      scopes: Array.isArray(item.scopes) ? item.scopes.filter((scope) => typeof scope === 'string') : [],
    }
  }
  const answered = item?.status === 'answered' && !item?.redacted
  const text = typeof item?.content === 'string' && item.content.length > 0 ? item.content : null
  return {
    ...base,
    role: 'assistant',
    state: 'done',
    restored: true,
    response: {
      httpStatus: 200,
      status: item?.redacted ? 'refused' : item?.status ?? 'refused',
      answer: answered ? text : null,
      citations: answered ? normalizeCitations(item.citations) : [],
      reason: answered ? null : text,
      errorCode: typeof item?.error_code === 'string' ? item.error_code : null,
      model: typeof item?.model === 'string' ? item.model : null,
      traceId: typeof item?.trace_id === 'string' ? item.trace_id : null,
    },
  }
}

export function normalizeConversation(item) {
  const summary = normalizeSummary(item)
  const messages = Array.isArray(item?.messages) ? item.messages.map(normalizeMessage) : []
  return { ...summary, messages, loaded: true, messageCount: messages.length || summary.messageCount }
}

/** Persistent conversations of the signed-in account. Ownership is decided by the server; a missing one is a 404. */
export function createConversationsApi(client) {
  const path = (id) => `/conversations/${encodeURIComponent(id)}`
  return {
    async list({ q = '', limit = 100, signal } = {}) {
      const result = body(await client.request('/conversations', { query: { q: q.trim() || undefined, limit }, signal }))
      return {
        items: Array.isArray(result.conversations) ? result.conversations.map(normalizeSummary) : [],
        total: Number.isFinite(result.total) ? result.total : 0,
      }
    },
    async create({ title, signal } = {}) {
      const result = body(await client.request('/conversations', { method: 'POST', json: title ? { title } : {}, signal }))
      return { ...normalizeSummary(result.conversation), loaded: true }
    },
    async get({ id, signal }) {
      return normalizeConversation(body(await client.request(path(id), { signal })).conversation)
    },
    async rename({ id, title, signal }) {
      return normalizeSummary(body(await client.request(path(id), { method: 'PATCH', json: { title }, signal })).conversation)
    },
    async remove({ id, signal }) {
      body(await client.request(path(id), { method: 'DELETE', signal }))
    },
    async removeAll({ signal } = {}) {
      const result = body(await client.request('/conversations', { method: 'DELETE', signal }))
      return Number.isFinite(result.deleted) ? result.deleted : 0
    },
  }
}
