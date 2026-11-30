import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'

import { authApi } from '../api/index.js'
import { setCsrfToken, setSessionProblemHandler } from '../api/session.js'
import { getPolicy } from '../config/roles.js'
import { classifyLogin } from '../utils/mfa.js'

const AuthContext = createContext(null)

const NOTICES = {
  not_authenticated: 'Your session has ended. Sign in again to continue.',
  account_suspended: 'Your account has been suspended. Contact an administrator.',
  account_rejected: 'Your registration was not approved.',
  account_pending: 'Your account is waiting for administrator approval.',
}

/**
 * Who is signed in. The truth lives on the server (an HttpOnly cookie that
 * JavaScript cannot read). This context only mirrors what /auth/me says, so the
 * interface can show the right navigation. Role checks here are for display;
 * every API call is authorized again on the server.
 *
 * status: 'loading' | 'anonymous' | 'authenticated' | 'error'
 */
export function AuthProvider({ children }) {
  const [state, setState] = useState({ status: 'loading', user: null, notice: null, error: null })

  const applySession = useCallback((session) => {
    setCsrfToken(session.csrf_token)
    setState({ status: 'authenticated', user: session.user, notice: null, error: null })
  }, [])

  const clearSession = useCallback((notice = null) => {
    setCsrfToken(null)
    setState({ status: 'anonymous', user: null, notice, error: null })
  }, [])

  const restore = useCallback(async () => {
    setState((s) => ({ ...s, status: 'loading', error: null }))
    try {
      const session = await authApi.me()
      if (session) applySession(session)
      else clearSession()
    } catch (error) {
      setCsrfToken(null)
      setState({ status: 'error', user: null, notice: null, error })
    }
  }, [applySession, clearSession])

  useEffect(() => {
    restore()
  }, [restore])

  // The server ended the session (expiry, logout elsewhere, suspension) while the app was open.
  useEffect(() => {
    setSessionProblemHandler((code) => clearSession(NOTICES[code] ?? NOTICES.not_authenticated))
    return () => setSessionProblemHandler(() => {})
  }, [clearSession])

  const login = useCallback(
    /**
     * Resolves { kind: 'session', user } once signed in, or { kind: 'mfa', step, challengeToken }
     * for an administrator, who is NOT signed in until the second step succeeds.
     */
    async ({ email, password, portal }) => {
      const result = classifyLogin(await authApi.login({ email, password, portal }))
      if (result.kind === 'session') {
        applySession(result.session)
        return { kind: 'session', user: result.session.user }
      }
      if (result.kind === 'mfa') return result
      throw new Error('The server sent an unexpected sign-in response.')
    },
    [applySession],
  )

  const logout = useCallback(async () => {
    try {
      await authApi.logout()
    } catch {
      /* the cookie may already be invalid; sign out locally either way */
    }
    // Conversation history is per tab and per account; remove it on an explicit sign-out.
    try {
      Object.keys(window.sessionStorage)
        .filter((key) => key.startsWith('rag.conversations.'))
        .forEach((key) => window.sessionStorage.removeItem(key))
    } catch {
      /* storage unavailable */
    }
    clearSession()
  }, [clearSession])

  const dismissNotice = useCallback(() => setState((s) => ({ ...s, notice: null })), [])

  const value = useMemo(() => {
    const user = state.user
    return {
      status: state.status,
      user,
      userId: user?.user_id ?? null,
      role: user?.role ?? null,
      policy: user ? getPolicy(user.role) : null,
      notice: state.notice,
      error: state.error,
      login,
      completeSignIn: applySession,
      logout,
      retry: restore,
      dismissNotice,
    }
  }, [state, login, applySession, logout, restore, dismissNotice])

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const value = useContext(AuthContext)
  if (!value) throw new Error('useAuth must be used inside AuthProvider')
  return value
}
