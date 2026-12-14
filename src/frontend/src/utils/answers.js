// Pure helpers for saving and rating answers (no React).

/** Only an answered response that has a trace ID can be saved or rated; the server enforces the same rule. */
export function isSaveable(message) {
  const response = message?.response
  return Boolean(message?.role === 'assistant' && message.state === 'done' && response && response.status === 'answered' && response.answer && response.traceId)
}

/** The conversation in this tab that holds an answer, so a saved answer can link back to it while it still exists. */
export function findConversationForTrace(conversations, traceId) {
  if (!traceId) return null
  return conversations.find((conversation) => conversation.messages.some((message) => message.response?.traceId === traceId)) ?? null
}

export function saveableTraceIds(conversation) {
  return (conversation?.messages ?? []).filter(isSaveable).map((message) => message.response.traceId)
}

export const COMMENT_LIMIT = 500

export function feedbackLabel(rating) {
  return rating === 'up' ? 'Helpful' : rating === 'down' ? 'Not helpful' : 'Not rated'
}

/** Filter saved answers by a search box. Matches the question, the answer and the cited file names. */
export function filterSaved(items, query) {
  const needle = String(query ?? '').trim().toLowerCase()
  if (!needle) return items
  return items.filter((item) =>
    [item.question, item.answer, ...item.citations.map((c) => c.filename ?? '')].some((text) => text.toLowerCase().includes(needle)),
  )
}
