import { ApiError, documentsError, normalizeCitations } from './errors.js'

function body(result) {
  if (!result.ok) throw documentsError(result.status, result.body)
  if (result.body === null || typeof result.body !== 'object') {
    throw new ApiError({ kind: 'unexpected', message: `The server sent an unexpected response (HTTP ${result.status}).`, status: result.status })
  }
  return result.body
}

/** Turn one saved-answer row from the backend into what the UI shows. Nothing is filled in. */
export function normalizeSaved(item) {
  return {
    traceId: String(item?.trace_id ?? ''),
    question: typeof item?.question === 'string' ? item.question : '',
    purpose: typeof item?.purpose === 'string' ? item.purpose : null,
    answer: typeof item?.answer === 'string' ? item.answer : '',
    citations: normalizeCitations(item?.citations),
    model: typeof item?.model === 'string' ? item.model : null,
    answeredAt: item?.answered_at ?? null,
    savedAt: item?.saved_at ?? null,
  }
}

export const RATINGS = ['up', 'down']

/**
 * Saved answers and feedback. The server holds the answer text and citations itself, so only an answer ID
 * (the response's trace ID) is ever sent, never content.
 */
export function createAnswersApi(client) {
  const path = (traceId, tail) => `/answers/${encodeURIComponent(traceId)}/${tail}`
  return {
    async save({ traceId, signal }) {
      const result = body(await client.request(path(traceId, 'save'), { method: 'POST', json: {}, signal }))
      return normalizeSaved(result.answer)
    },

    async unsave({ traceId, signal }) {
      body(await client.request(path(traceId, 'save'), { method: 'DELETE', signal }))
    },

    async listSaved({ signal } = {}) {
      const result = body(await client.request('/saved-answers', { signal }))
      return Array.isArray(result.answers) ? result.answers.map(normalizeSaved) : []
    },

    async setFeedback({ traceId, rating, comment, signal }) {
      if (!RATINGS.includes(rating)) throw new Error(`Unknown rating: ${rating}`)
      const trimmed = typeof comment === 'string' ? comment.trim() : ''
      const result = body(
        await client.request(path(traceId, 'feedback'), {
          method: 'PUT',
          json: trimmed ? { rating, comment: trimmed } : { rating },
          signal,
        }),
      )
      return { rating: result.feedback.rating, comment: result.feedback.comment ?? null }
    },

    async clearFeedback({ traceId, signal }) {
      body(await client.request(path(traceId, 'feedback'), { method: 'DELETE', signal }))
    },

    /** { [traceId]: { saved, rating, comment } } for the caller's own answers. */
    async states({ traceIds, signal }) {
      const ids = [...new Set(traceIds)].slice(0, 50)
      if (ids.length === 0) return {}
      const result = body(await client.request('/answers/status', { query: { ids: ids.join(',') }, signal }))
      return result.states && typeof result.states === 'object' ? result.states : {}
    },
  }
}
