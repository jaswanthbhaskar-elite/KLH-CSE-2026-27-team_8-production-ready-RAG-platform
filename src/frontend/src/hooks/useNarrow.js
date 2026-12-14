import { useEffect, useState } from 'react'

const QUERY = '(max-width: 900px)'

/** True on phone-sized screens, where the sidebar is a drawer and the icon rail does not apply. */
export function useNarrow() {
  const [narrow, setNarrow] = useState(() => {
    try {
      return window.matchMedia(QUERY).matches
    } catch {
      return false
    }
  })
  useEffect(() => {
    let query
    try {
      query = window.matchMedia(QUERY)
    } catch {
      return undefined
    }
    const onChange = (event) => setNarrow(event.matches)
    query.addEventListener('change', onChange)
    return () => query.removeEventListener('change', onChange)
  }, [])
  return narrow
}
