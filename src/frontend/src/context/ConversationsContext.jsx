import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'

import { conversationsApi } from '../api/index.js'
import { clearStoredConversations } from '../utils/conversations.js'
import { mergeList } from '../utils/history.js'

const ConversationsContext = createContext(null)

/**
 * The signed-in account's conversations, kept on the server (SQLite) and mirrored here.
 * The list loads when this mounts; one conversation's messages load when it is opened (`open`).
 * Mount it with key={userId} so another account never sees this one's data in memory.
 * `status`: 'loading' | 'ready' | 'error' (the list could not be loaded; `reload` tries again).
 */
export function ConversationsProvider({ userId, children }) {
  const [conversations, setConversations] = useState([])
  const [status, setStatus] = useState('loading')
  const [error, setError] = useState(null)
  const latest = useRef(conversations)
  latest.current = conversations
  const alive = useRef(true)

  useEffect(() => {
    alive.current = true
    // Earlier versions kept chats in this tab's sessionStorage. They now live on the server, so drop the old copies.
    clearStoredConversations(window.sessionStorage)
    return () => {
      alive.current = false
    }
  }, [])

  const reload = useCallback(async ({ quiet = false } = {}) => {
    if (!quiet) setStatus('loading')
    try {
      const { items } = await conversationsApi.list()
      if (!alive.current) return
      setConversations((current) => mergeList(current, items))
      setStatus('ready')
      setError(null)
    } catch (failure) {
      if (!alive.current) return
      if (!quiet) {
        setError(failure)
        setStatus('error')
      }
    }
  }, [])

  useEffect(() => {
    reload()
  }, [reload, userId])

  const add = useCallback((conversation) => {
    setConversations((list) => [conversation, ...list.filter((item) => item.id !== conversation.id)])
    return conversation
  }, [])

  const update = useCallback((id, updater) => {
    setConversations((list) => list.map((item) => (item.id === id ? updater(item) : item)))
  }, [])

  /** Load one conversation's messages from the server (a 404 error means it is not this account's or does not exist). */
  const open = useCallback(async (id) => {
    const full = await conversationsApi.get({ id })
    if (alive.current) setConversations((list) => [full, ...list.filter((item) => item.id !== id)].sort((a, b) => String(b.updatedAt).localeCompare(String(a.updatedAt))))
    return full
  }, [])

  const rename = useCallback(async (id, title) => {
    const saved = await conversationsApi.rename({ id, title })
    if (alive.current) setConversations((list) => list.map((item) => (item.id === id ? { ...item, title: saved.title, titleSource: 'user' } : item)))
    return saved
  }, [])

  const remove = useCallback(async (id) => {
    await conversationsApi.remove({ id })
    if (alive.current) setConversations((list) => list.filter((item) => item.id !== id))
  }, [])

  const clearAll = useCallback(async () => {
    const count = await conversationsApi.removeAll()
    if (alive.current) setConversations([])
    return count
  }, [])

  const get = useCallback((id) => latest.current.find((item) => item.id === id) ?? null, [])

  const value = useMemo(
    () => ({ conversations, status, error, reload, add, update, open, rename, remove, clearAll, get }),
    [conversations, status, error, reload, add, update, open, rename, remove, clearAll, get],
  )

  return <ConversationsContext.Provider value={value}>{children}</ConversationsContext.Provider>
}

export function useConversations() {
  const value = useContext(ConversationsContext)
  if (!value) throw new Error('useConversations must be used inside ConversationsProvider')
  return value
}
