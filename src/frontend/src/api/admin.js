import { ApiError, documentsError } from './errors.js'

function body(result) {
  if (!result.ok) throw documentsError(result.status, result.body)
  if (result.body === null || typeof result.body !== 'object') {
    throw new ApiError({ kind: 'unexpected', message: `The server sent an unexpected response (HTTP ${result.status}).`, status: result.status })
  }
  return result.body
}

export const ANALYTICS_SECTIONS = ['knowledge', 'queries', 'feedback', 'usage']

export const USER_ACTIONS = ['approve', 'reject', 'suspend', 'reinstate']

/** Administrator-only endpoints: user management, search index, language model status. */
export function createAdminApi(client) {
  return {
    listUsers({ status, signal } = {}) {
      return client.request('/admin/users', { query: { status }, signal }).then(body)
    },

    decideUser({ userId, action, reason, signal }) {
      if (!USER_ACTIONS.includes(action)) throw new Error(`Unknown action: ${action}`)
      return client
        .request(`/admin/users/${encodeURIComponent(userId)}/${action}`, {
          method: 'POST',
          json: reason ? { reason } : {},
          signal,
        })
        .then(body)
    },

    indexStatus({ signal } = {}) {
      return client.request('/admin/index/status', { signal }).then(body)
    },

    rebuildIndex({ signal } = {}) {
      // Embedding every passage can take a while on the first run.
      return client.request('/admin/index/rebuild', { method: 'POST', signal, timeout: 600000 }).then(body)
    },

    /** One analytics section. Aggregates only; the backend never sends questions, answers or user identities. */
    analytics({ section, signal }) {
      if (!ANALYTICS_SECTIONS.includes(section)) throw new Error(`Unknown analytics section: ${section}`)
      return client.request(`/admin/analytics/${section}`, { signal }).then(body)
    },

    llmStatus({ signal } = {}) {
      return client.request('/admin/llm/status', { signal, timeout: 15000 }).then(body)
    },
  }
}
