import { useEffect } from 'react'

/** Calls onDismiss on Escape, and on a pointer press outside `ref`. */
export function useDismiss(ref, onDismiss, active = true) {
  useEffect(() => {
    if (!active) return undefined

    function onKeyDown(event) {
      if (event.key === 'Escape') {
        event.stopPropagation()
        onDismiss()
      }
    }
    function onPointerDown(event) {
      if (ref.current && !ref.current.contains(event.target)) onDismiss()
    }

    document.addEventListener('keydown', onKeyDown)
    document.addEventListener('pointerdown', onPointerDown)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
      document.removeEventListener('pointerdown', onPointerDown)
    }
  }, [ref, onDismiss, active])
}
