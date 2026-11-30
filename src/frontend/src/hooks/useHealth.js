import { useEffect, useState } from 'react'

import { fetchHealth } from '../api/index.js'

/** Polls GET /health. Returns 'checking' | 'online' | 'offline'. */
export function useHealth(intervalMs = 30000) {
  const [state, setState] = useState('checking')

  useEffect(() => {
    let cancelled = false
    const controller = new AbortController()

    async function check() {
      try {
        const healthy = await fetchHealth(controller.signal)
        if (!cancelled) setState(healthy ? 'online' : 'offline')
      } catch {
        if (!cancelled) setState('offline')
      }
    }

    check()
    const timer = setInterval(check, intervalMs)
    return () => {
      cancelled = true
      controller.abort()
      clearInterval(timer)
    }
  }, [intervalMs])

  return state
}
