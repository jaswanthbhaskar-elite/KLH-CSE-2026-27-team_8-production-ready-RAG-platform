import { useCallback, useEffect, useRef, useState } from 'react'

import { answersApi } from '../api/index.js'
import { useToast } from '../context/ToastContext.jsx'

const BLANK = { saved: false, rating: null, comment: null, busy: false }

/**
 * Saved and rating state for the answers on screen, keyed by trace ID.
 * Changes show at once and are put back if the server refuses, with a message. The server is the source of
 * truth: state is loaded from it, and an answer that is not the signed-in account's is simply "not saved".
 */
export function useAnswerActions() {
  const toast = useToast()
  const [states, setStates] = useState({})
  const latest = useRef(states)
  latest.current = states
  const requested = useRef(new Set())
  const alive = useRef(true)

  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])

  const patch = useCallback((traceId, change) => {
    if (alive.current) setStates((current) => ({ ...current, [traceId]: { ...BLANK, ...current[traceId], ...change } }))
  }, [])

  const refresh = useCallback(async (traceIds) => {
    const fresh = traceIds.filter((id) => !requested.current.has(id))
    if (fresh.length === 0) return
    fresh.forEach((id) => requested.current.add(id))
    try {
      const result = await answersApi.states({ traceIds: fresh })
      if (!alive.current) return
      setStates((current) => {
        const next = { ...current }
        for (const id of fresh) {
          const item = result[id] ?? {}
          next[id] = { ...BLANK, ...current[id], saved: Boolean(item.saved), rating: item.rating ?? null, comment: item.comment ?? null }
        }
        return next
      })
    } catch {
      fresh.forEach((id) => requested.current.delete(id)) // try again next time; the buttons still work
    }
  }, [])

  const get = useCallback((traceId) => states[traceId] ?? BLANK, [states])

  const toggleSave = useCallback(
    async (traceId) => {
      const before = latest.current[traceId] ?? BLANK
      if (before.busy) return
      patch(traceId, { saved: !before.saved, busy: true })
      try {
        if (before.saved) await answersApi.unsave({ traceId })
        else await answersApi.save({ traceId })
        patch(traceId, { busy: false })
        toast.success(before.saved ? 'Removed from saved answers.' : 'Saved. Find it under Saved answers.')
      } catch (error) {
        patch(traceId, { saved: before.saved, busy: false })
        toast.error(error?.message ?? 'That could not be saved.')
      }
    },
    [patch, toast],
  )

  /** Rate an answer. Choosing the rating you already gave takes it back. Returns true when a rating is now set. */
  const rate = useCallback(
    async (traceId, rating, comment) => {
      const before = latest.current[traceId] ?? BLANK
      if (before.busy) return before.rating !== null
      const withdraw = comment === undefined && before.rating === rating
      patch(traceId, { rating: withdraw ? null : rating, comment: withdraw ? null : comment ?? before.comment, busy: true })
      try {
        if (withdraw) await answersApi.clearFeedback({ traceId })
        else {
          const saved = await answersApi.setFeedback({ traceId, rating, comment: comment ?? before.comment })
          patch(traceId, { rating: saved.rating, comment: saved.comment })
        }
        patch(traceId, { busy: false })
        return !withdraw
      } catch (error) {
        patch(traceId, { rating: before.rating, comment: before.comment, busy: false })
        toast.error(error?.message ?? 'Your feedback could not be saved.')
        return before.rating !== null
      }
    },
    [patch, toast],
  )

  return { get, refresh, toggleSave, rate }
}
