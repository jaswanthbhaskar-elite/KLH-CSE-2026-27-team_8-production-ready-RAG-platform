import { useCallback, useEffect, useRef, useState } from 'react'

import { adminApi } from '../api/index.js'

/** Loads GET /admin/users. status: 'loading' | 'ready' | 'error'. */
export function useUsers() {
  const [state, setState] = useState({ status: 'loading', users: [], counts: {}, error: null })
  const controller = useRef(null)

  const reload = useCallback(async ({ quiet = false } = {}) => {
    controller.current?.abort()
    const current = new AbortController()
    controller.current = current
    if (!quiet) setState((s) => ({ ...s, status: 'loading', error: null }))
    try {
      const body = await adminApi.listUsers({ signal: current.signal })
      setState({ status: 'ready', users: body.users ?? [], counts: body.counts ?? {}, error: null })
    } catch (error) {
      if (current.signal.aborted) return
      setState((s) => ({ ...s, status: 'error', error }))
    }
  }, [])

  useEffect(() => {
    reload()
    return () => controller.current?.abort()
  }, [reload])

  return { ...state, reload }
}
