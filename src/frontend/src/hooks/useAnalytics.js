import { useCallback, useEffect, useRef, useState } from 'react'

import { adminApi } from '../api/index.js'
import { ANALYTICS_SECTIONS } from '../api/admin.js'

const LOADING = { status: 'loading', data: null, error: null }

/**
 * Loads the four analytics sections independently, so one failing section does not blank the others.
 * Each entry is { status: 'loading' | 'ready' | 'error', data, error }.
 */
export function useAnalytics() {
  const [sections, setSections] = useState(() => Object.fromEntries(ANALYTICS_SECTIONS.map((name) => [name, LOADING])))
  const controller = useRef(null)

  const load = useCallback(() => {
    controller.current?.abort()
    const current = new AbortController()
    controller.current = current
    setSections((s) => Object.fromEntries(ANALYTICS_SECTIONS.map((name) => [name, { ...(s[name] ?? LOADING), status: 'loading', error: null }])))
    for (const section of ANALYTICS_SECTIONS) {
      adminApi
        .analytics({ section, signal: current.signal })
        .then((data) => {
          if (!current.signal.aborted) setSections((s) => ({ ...s, [section]: { status: 'ready', data, error: null } }))
        })
        .catch((error) => {
          if (!current.signal.aborted) setSections((s) => ({ ...s, [section]: { status: 'error', data: s[section]?.data ?? null, error } }))
        })
    }
  }, [])

  useEffect(() => {
    load()
    return () => controller.current?.abort()
  }, [load])

  return { sections, reload: load }
}
