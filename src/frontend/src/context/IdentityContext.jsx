import { createContext, useCallback, useContext, useMemo, useState } from 'react'

import { getIdentity, getPolicy } from '../config/roles.js'

const KEY = 'rag.identity.v1'
const IdentityContext = createContext(null)

function readStoredUserId() {
  try {
    const stored = window.localStorage.getItem(KEY)
    return getIdentity(stored) ? stored : null
  } catch {
    return null
  }
}

/**
 * The development identity. It is only a user ID that the backend trusts as
 * sent: there is no password or token, so this is NOT authentication.
 * Only the ID is stored (localStorage), never anything about documents.
 */
export function IdentityProvider({ children }) {
  const [userId, setUserId] = useState(readStoredUserId)

  const signIn = useCallback((nextUserId) => {
    if (!getIdentity(nextUserId)) return
    try {
      window.localStorage.setItem(KEY, nextUserId)
    } catch {
      /* storage blocked: the identity just will not persist */
    }
    setUserId(nextUserId)
  }, [])

  const signOut = useCallback(() => {
    try {
      window.localStorage.removeItem(KEY)
    } catch {
      /* ignore */
    }
    setUserId(null)
  }, [])

  const value = useMemo(() => {
    const identity = getIdentity(userId)
    return {
      identity,
      userId: identity?.userId ?? null,
      role: identity?.role ?? null,
      policy: identity ? getPolicy(identity.role) : null,
      signIn,
      signOut,
    }
  }, [userId, signIn, signOut])

  return <IdentityContext.Provider value={value}>{children}</IdentityContext.Provider>
}

export function useIdentity() {
  const value = useContext(IdentityContext)
  if (!value) throw new Error('useIdentity must be used inside IdentityProvider')
  return value
}
