import { normalizeQueryResult } from './errors.js'

/**
 * POST /query. The account comes from the session cookie, so the request
 * carries only the question, purpose and collections.
 *
 * The backend returns HTTP 200 with status "refused" for authorization failures,
 * and the same shape for 422 and 500. All of those resolve to a response object.
 * 401 and 403 use the shared error shape and are turned into one too, so the chat
 * shows a message; the client's session handler separately returns the user to sign-in.
 */
export function createQueryApi(client) {
  return {
    async ask({ question, purpose, scopes, conversationId, signal }) {
      const result = await client.request('/query', {
        method: 'POST',
        json: conversationId
          ? { question, purpose, knowledge_scope: scopes, conversation_id: conversationId }
          : { question, purpose, knowledge_scope: scopes },
        signal,
        timeout: 180000, // a local model can be slow, especially on the first request after it loads
      })
      return normalizeQueryResult(result)
    },
  }
}
