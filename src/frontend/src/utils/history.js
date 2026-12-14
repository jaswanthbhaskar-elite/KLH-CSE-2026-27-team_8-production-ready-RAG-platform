// Pure helpers for the server-backed conversation list (no React).

/**
 * Merge a fresh server list into what is already in memory. Conversations already loaded keep their messages; a loaded
 * conversation that has messages but is not in the list yet is kept, because the server saves a turn just after
 * it answers and the list can be read in between.
 */
export function mergeList(current, fromServer) {
  const known = new Map(current.map((item) => [item.id, item]))
  const merged = fromServer.map((summary) => {
    const old = known.get(summary.id)
    if (!old?.loaded) return summary
    return { ...old, title: summary.title, titleSource: summary.titleSource, updatedAt: summary.updatedAt ?? old.updatedAt, messageCount: summary.messageCount }
  })
  const listed = new Set(fromServer.map((item) => item.id))
  const pending = current.filter((item) => item.loaded && item.messages.length > 0 && !listed.has(item.id))
  return [...pending, ...merged].sort((a, b) => String(b.updatedAt).localeCompare(String(a.updatedAt)))
}

/** Questions asked across the account's conversations, from loaded messages where known and the stored count otherwise. */
export function questionCount(conversation) {
  if (conversation.loaded || conversation.messages?.length > 0) return conversation.messages.filter((message) => message.role === 'user').length
  return Math.floor((conversation.messageCount ?? 0) / 2)
}

/** The error shown to the person for a failed history call. */
export function historyErrorText(error, fallback) {
  return error?.kind === 'unreachable' ? error.message : error?.message || fallback
}
