import { ApiError, documentsError } from './errors.js'

function body(result) {
  if (!result.ok) throw documentsError(result.status, result.body)
  if (result.body === null || typeof result.body !== 'object') {
    throw new ApiError({ kind: 'unexpected', message: `The server sent an unexpected response (HTTP ${result.status}).`, status: result.status })
  }
  return result.body
}

const list = (value) => (Array.isArray(value) ? value : [])
const text = (value) => (typeof value === 'string' ? value : '')

/** One notification exactly as the server sent it; nothing is filled in. */
export function normalizeNotification(item) {
  const x = item && typeof item === 'object' ? item : {}
  return {
    id: text(x.notification_id),
    category: text(x.category) || 'general',
    priority: text(x.priority) || 'medium',
    title: text(x.title),
    message: text(x.message),
    sender: text(x.sender_name),
    createdAt: typeof x.created_at === 'string' ? x.created_at : null,
    read: x.read === true,
    source: text(x.source) || 'manual',
    studentId: text(x.student_id),
    studentName: text(x.student_name),
  }
}

/** Student alerts. The first group is for student accounts (their own notifications); the rest are administrator-only. The server enforces both. */
export function createAlertsApi(client) {
  return {
    async mine({ status = 'all', limit = 50, offset = 0, signal } = {}) {
      const b = body(await client.request('/notifications', { query: { status, limit, offset }, signal }))
      return { notifications: list(b.notifications).map(normalizeNotification), total: b.total ?? 0, unread: b.unread ?? 0, matching: b.matching ?? 0, linked: b.linked === true }
    },
    async unreadCount({ signal } = {}) {
      const b = body(await client.request('/notifications/unread-count', { signal }))
      return Number.isInteger(b.unread) ? b.unread : 0
    },
    markRead({ id, signal }) {
      return client.request(`/notifications/${encodeURIComponent(id)}/read`, { method: 'POST', signal }).then(body)
    },
    markAllRead({ signal } = {}) {
      return client.request('/notifications/read-all', { method: 'POST', signal }).then(body)
    },

    students({ signal } = {}) {
      return client.request('/admin/students', { signal }).then(body)
    },
    linkStudent({ studentId, email, signal }) {
      return client.request(`/admin/students/${encodeURIComponent(studentId)}/link`, { method: 'PUT', json: { email: email || null }, signal }).then(body)
    },
    getSettings({ signal } = {}) {
      return client.request('/admin/alerts/settings', { signal }).then(body)
    },
    setThreshold({ value, signal }) {
      return client.request('/admin/alerts/settings', { method: 'PUT', json: { attendance_threshold: value }, signal }).then(body)
    },
    async suggestions({ signal } = {}) {
      const b = body(await client.request('/admin/alerts/suggestions', { signal }))
      return { suggestions: list(b.suggestions), threshold: b.attendance_threshold }
    },
    decideSuggestions({ ids, approve, signal }) {
      return client.request(`/admin/alerts/suggestions/${approve ? 'approve' : 'dismiss'}`, { method: 'POST', json: { suggestion_ids: ids }, signal }).then(body)
    },
    /** Only recipients, category, priority, title and message are sent. The sender is always the signed-in administrator. */
    create({ studentIds, category, priority, title, message, signal }) {
      return client.request('/admin/alerts/notifications', { method: 'POST', json: { student_ids: studentIds, category, priority, title, message }, signal }).then(body)
    },
    async sent({ limit = 50, signal } = {}) {
      const b = body(await client.request('/admin/alerts/notifications', { query: { limit }, signal }))
      return list(b.notifications).map(normalizeNotification)
    },
  }
}
