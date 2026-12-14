import { useCallback, useEffect, useRef, useState } from 'react'

import { answersApi } from '../api/index.js'

/** GET /saved-answers. status: 'loading' | 'ready' | 'error'. */
export function useSavedAnswers() {
  const [state, setState] = useState({ status: 'loading', items: [], error: null })
  const controller = useRef(null)

  const reload = useCallback(async () => {
    controller.current?.abort()
    const current = new AbortController()
    controller.current = current
    setState((s) => ({ ...s, status: 'loading', error: null }))
    try {
      const items = await answersApi.listSaved({ signal: current.signal })
      setState({ status: 'ready', items, error: null })
    } catch (error) {
      if (current.signal.aborted) return
      setState((s) => ({ ...s, status: 'error', error }))
    }
  }, [])

  useEffect(() => {
    reload()
    return () => controller.current?.abort()
  }, [reload])

  const removeLocal = useCallback((traceId) => setState((s) => ({ ...s, items: s.items.filter((i) => i.traceId !== traceId) })), [])
  const restoreLocal = useCallback((item) => setState((s) => ({ ...s, items: [item, ...s.items].sort((a, b) => String(b.savedAt).localeCompare(String(a.savedAt))) })), [])

  return { ...state, reload, removeLocal, restoreLocal }
}
