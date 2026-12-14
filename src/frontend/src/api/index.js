import { createAdminApi } from './admin.js'
import { createAlertsApi } from './alerts.js'
import { createAnswersApi } from './answers.js'
import { createAuthApi } from './auth.js'
import { createClient } from './client.js'
import { createConversationsApi } from './conversations.js'
import { createDocumentsApi } from './documents.js'
import { createInvestigationsApi } from './investigations.js'
import { createQueryApi } from './query.js'
import { getCsrfToken, reportSessionProblem } from './session.js'

// "/api" is forwarded to the backend by the Vite dev and preview servers.
const baseUrl = import.meta.env.VITE_API_BASE_URL || '/api'

export const client = createClient({ baseUrl, getCsrfToken, onSessionProblem: reportSessionProblem })
export const authApi = createAuthApi(client)
export const queryApi = createQueryApi(client)
export const documentsApi = createDocumentsApi(client)
export const adminApi = createAdminApi(client)
export const answersApi = createAnswersApi(client)
export const conversationsApi = createConversationsApi(client)
export const investigationsApi = createInvestigationsApi(client)
export const alertsApi = createAlertsApi(client)

export async function fetchHealth(signal) {
  const result = await client.request('/health', { signal, timeout: 5000 })
  return result.ok && result.body?.status === 'healthy'
}
