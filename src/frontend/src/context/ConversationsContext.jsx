import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'

import { clearStoredConversations, createConversation, loadConversations, saveConversations } from '../utils/conversations.js'

const ConversationsContext = createContext(null)

/**
 * Conversation history for ONE user ID, kept in sessionStorage.
 * Mount it with key={userId} so switching identity starts from that user's
 * own history only.
 */
export function ConversationsProvider({ userId, children }) {
  const [conversations, setConversations] = useState(() => loadConversations(window.sessionStorage, userId))
  const latest = useRef(conversations)
  latest.current = conversations

  useEffect(() => {
    saveConversations(window.sessionStorage, userId, conversations)
  }, [userId, conversations])

  const add = useCallback((conversation = createConversation()) => {
    setConversations((list) => [conversation, ...list.filter((item) => item.id !== conversation.id)])
    return conversation
  }, [])

  const update = useCallback((id, updater) => {
    setConversations((list) => list.map((item) => (item.id === id ? updater(item) : item)))
  }, [])

  const remove = useCallback((id) => {
    setConversations((list) => list.filter((item) => item.id !== id))
  }, [])

  const clearAll = useCallback(() => {
    clearStoredConversations(window.sessionStorage)
    setConversations([])
  }, [])

  const get = useCallback((id) => latest.current.find((item) => item.id === id) ?? null, [])

  const value = useMemo(
    () => ({ conversations, add, update, remove, clearAll, get }),
    [conversations, add, update, remove, clearAll, get],
  )

  return <ConversationsContext.Provider value={value}>{children}</ConversationsContext.Provider>
}

export function useConversations() {
  const value = useContext(ConversationsContext)
  if (!value) throw new Error('useConversations must be used inside ConversationsProvider')
  return value
}
