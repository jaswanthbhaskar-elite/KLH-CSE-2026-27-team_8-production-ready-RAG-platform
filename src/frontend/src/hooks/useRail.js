import { useCallback, useState } from 'react'

const KEY = 'rag.rail.v1'

function read() {
  try {
    return window.localStorage.getItem(KEY) === '1'
  } catch {
    return false
  }
}

/** Whether the desktop sidebar is collapsed to an icon rail. A per-browser convenience; storage may be blocked. */
export function useRail() {
  const [collapsed, setCollapsed] = useState(read)
  const toggle = useCallback(() => {
    setCollapsed((value) => {
      const next = !value
      try {
        window.localStorage.setItem(KEY, next ? '1' : '0')
      } catch {
        /* storage unavailable: the choice lasts until reload */
      }
      return next
    })
  }, [])
  return { collapsed, toggle }
}
