// Presentation helpers for Student Academic Alerts. Labels and tones only; the server decides everything else.

export const CATEGORIES = [
  { id: 'attendance', label: 'Attendance', tone: 'warn' },
  { id: 'assignments', label: 'Assignments', tone: 'info' },
  { id: 'examinations', label: 'Examinations', tone: 'danger' },
  { id: 'academic_performance', label: 'Academic Performance', tone: 'accent' },
  { id: 'timetable', label: 'Timetable', tone: 'info' },
  { id: 'general', label: 'General Announcements', tone: 'neutral' },
]

export const PRIORITIES = [
  { id: 'low', label: 'Low', tone: 'neutral' },
  { id: 'medium', label: 'Medium', tone: 'warn' },
  { id: 'high', label: 'High', tone: 'danger' },
]

export const STATUS_FILTERS = [
  { id: 'all', label: 'All' },
  { id: 'unread', label: 'Unread' },
  { id: 'read', label: 'Read' },
]

export const categoryMeta = (id) => CATEGORIES.find((c) => c.id === id) ?? { id, label: id || 'General', tone: 'neutral' }
export const priorityMeta = (id) => PRIORITIES.find((p) => p.id === id) ?? { id, label: id || 'Medium', tone: 'neutral' }

/** "3 unread" style badge text; null when there is nothing to show. Capped so the sidebar pill stays narrow. */
export function badgeText(count) {
  if (!Number.isInteger(count) || count <= 0) return null
  return count > 99 ? '99+' : String(count)
}

/** Client-side check before sending. The server validates again and is the only authority. */
export function validateDraft({ studentIds, category, priority, title, message }) {
  const problems = []
  if (!Array.isArray(studentIds) || studentIds.length === 0) problems.push('Choose at least one student.')
  if (!CATEGORIES.some((c) => c.id === category)) problems.push('Choose a category.')
  if (!PRIORITIES.some((p) => p.id === priority)) problems.push('Choose a priority.')
  const t = (title ?? '').trim()
  const m = (message ?? '').trim()
  if (t.length < 3) problems.push('The title needs at least 3 characters.')
  if (t.length > 120) problems.push('The title can be at most 120 characters.')
  if (m.length < 5) problems.push('The message needs at least 5 characters.')
  if (m.length > 1000) problems.push('The message can be at most 1000 characters.')
  return problems
}
