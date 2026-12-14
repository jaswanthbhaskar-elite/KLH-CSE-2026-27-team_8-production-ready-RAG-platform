// Pure helpers for the Home dashboard (no React). Everything shown comes from real data the page was given;
// nothing here estimates or invents a figure.

import { SCOPES } from '../config/roles.js'
import { questionCount } from './history.js'

export function greeting(hour) {
  if (!Number.isFinite(hour)) return 'Welcome'
  if (hour < 5) return 'Working late'
  if (hour < 12) return 'Good morning'
  if (hour < 18) return 'Good afternoon'
  return 'Good evening'
}

export function firstName(fullName) {
  const first = String(fullName ?? '').trim().split(/\s+/)[0]
  return first || ''
}

/** Documents per collection from GET /documents (admin only). Collections with none are 0, which is a real count there. */
export function collectionCounts(documents) {
  const counts = Object.fromEntries(SCOPES.map((scope) => [scope.id, 0]))
  for (const doc of documents ?? []) {
    if (doc.knowledge_scope in counts) counts[doc.knowledge_scope] += 1
  }
  return counts
}

/** How many conversations the account has and how many questions were asked in them (saved on the server). */
export function sessionStats(conversations) {
  const list = conversations ?? []
  const questions = list.reduce((total, conversation) => total + questionCount(conversation), 0)
  return { chats: list.length, questions }
}

/** The newest chats and saved answers, merged newest first. */
export function recentActivity(conversations, saved, limit = 6) {
  const chats = (conversations ?? [])
    .filter((conversation) => conversation.messages.length > 0 || conversation.messageCount > 0)
    .map((conversation) => ({ kind: 'chat', id: conversation.id, title: conversation.title, at: conversation.updatedAt, to: `/c/${conversation.id}` }))
  const answers = (saved ?? []).map((item) => ({ kind: 'saved', id: item.traceId, title: item.question || 'Untitled question', at: item.savedAt, to: '/saved' }))
  return [...chats, ...answers].sort((a, b) => String(b.at).localeCompare(String(a.at))).slice(0, limit)
}

/**
 * Group activity items (newest first) under "Today", "Yesterday" or a date, for the timeline.
 * `now` is injected so it can be tested; day boundaries are the viewer's local day.
 */
export function groupByDay(items, now = new Date()) {
  const startOf = (date) => new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime()
  const today = startOf(now)
  const groups = []
  for (const item of items ?? []) {
    const date = new Date(item.at)
    let label = 'Earlier'
    if (!Number.isNaN(date.getTime())) {
      const diff = Math.round((today - startOf(date)) / 86400000)
      label = diff <= 0 ? 'Today' : diff === 1 ? 'Yesterday' : date.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
    }
    const last = groups[groups.length - 1]
    if (last && last.label === label) last.items.push(item)
    else groups.push({ label, items: [item] })
  }
  return groups
}
