import { useCallback, useEffect, useRef, useState } from 'react'

import { documentsApi } from '../api/index.js'

/** Loads GET /documents. status: 'loading' | 'ready' | 'error'. */
export function useDocuments() {
  const [state, setState] = useState({ status: 'loading', documents: [], error: null })
  const controller = useRef(null)

  const reload = useCallback(
    async ({ quiet = false } = {}) => {
      controller.current?.abort()
      const current = new AbortController()
      controller.current = current
      if (!quiet) setState((s) => ({ ...s, status: 'loading', error: null }))
      try {
        const body = await documentsApi.list({ signal: current.signal })
        setState({ status: 'ready', documents: Array.isArray(body.documents) ? body.documents : [], error: null })
      } catch (error) {
        if (current.signal.aborted) return
        setState((s) => ({ ...s, status: 'error', error }))
      }
    },
    [],
  )

  useEffect(() => {
    reload()
    return () => controller.current?.abort()
  }, [reload])

  return { ...state, reload }
}
