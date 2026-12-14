import { useCallback, useEffect, useState } from 'react'

import { alertsApi } from '../api/index.js'

const EVENT = 'notifications:changed'
const POLL_MS = 60000

/** Tell every badge to refresh (after reading, or after new data arrives). */
export function announceNotificationChange() {
  if (typeof window !== 'undefined') window.dispatchEvent(new Event(EVENT))
}

/** The student's unread count for the sidebar badge. Only runs for student accounts; fails quietly (a badge must never break the page). */
export function useUnreadCount(enabled) {
  const [count, setCount] = useState(0)
  const refresh = useCallback(async () => {
    if (!enabled) return
    try {
      setCount(await alertsApi.unreadCount())
    } catch {
      /* keep the last known count */
    }
  }, [enabled])

  useEffect(() => {
    if (!enabled) {
      setCount(0)
      return undefined
    }
    refresh()
    const timer = setInterval(refresh, POLL_MS)
    window.addEventListener(EVENT, refresh)
    return () => {
      clearInterval(timer)
      window.removeEventListener(EVENT, refresh)
    }
  }, [enabled, refresh])

  return count
}
