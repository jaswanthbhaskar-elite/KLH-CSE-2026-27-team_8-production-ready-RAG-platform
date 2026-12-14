// Pure helpers behind the analytics charts (no React). Every figure comes from the backend;
// these functions only scale and label it. A value of null means "not collected", which is NOT zero.

export const OUTCOME_LABELS = {
  answered: 'Answered',
  refused: 'Refused',
  needs_review: 'Needs review',
}

export const REASON_LABELS = {
  insufficient_context: 'Not enough information',
  access_denied: 'Access denied by role rules',
  no_sources: 'No sources found',
  low_relevance: 'Low relevance',
  conflicting_evidence: 'Conflicting evidence',
  unsupported_answer: 'Answer withheld',
  uncited_answer: 'No citation',
  validation_error: 'Validation error',
  grounding_error: 'Grounding error',
  rate_limited: 'Rate limited',
  generation_busy: 'Server busy',
  internal_error: 'Server error',
  index_not_built: 'Index not built',
  retrieval_unavailable: 'Retrieval unavailable',
  ollama_unavailable: 'Model unavailable',
}

export function reasonLabel(code) {
  return REASON_LABELS[code] ?? String(code ?? 'unknown').replace(/_/g, ' ')
}

export function formatPercent(fraction, digits = 0) {
  return typeof fraction === 'number' && Number.isFinite(fraction) ? `${(fraction * 100).toFixed(digits)}%` : '-'
}

/** Width of a bar as a percentage of the largest value (0 when there is nothing to draw). */
export function barPercent(value, max) {
  if (!Number.isFinite(value) || !Number.isFinite(max) || max <= 0 || value <= 0) return 0
  return Math.min(100, (value / max) * 100)
}

export function maxOf(values) {
  const finite = values.filter((v) => Number.isFinite(v))
  return finite.length ? Math.max(...finite) : 0
}

/**
 * Lay out the daily stacked bars. Days with no collected data (total === null) are marked `unknown`, drawn as
 * a hatched placeholder, and never counted as zero.
 */
export function dailyBars(daily, height = 120) {
  const rows = Array.isArray(daily) ? daily : []
  const peak = maxOf(rows.map((d) => d.total))
  return rows.map((d) => {
    if (d.total === null || d.total === undefined) return { date: d.date, unknown: true, total: null, segments: [], height: 0 }
    const scale = peak > 0 ? height / peak : 0
    const segments = ['answered', 'needs_review', 'refused'].map((key) => ({ key, value: d[key] ?? 0, height: (d[key] ?? 0) * scale }))
    return { date: d.date, unknown: false, total: d.total, segments, height: d.total * scale }
  })
}

export function hasAnyCollectedDay(daily) {
  return (daily ?? []).some((d) => d.total !== null && d.total !== undefined)
}

/** Donut arcs from { label, value } items. Returns [] when the total is zero. */
export function donutArcs(items, radius = 42) {
  const total = items.reduce((sum, item) => sum + (item.value > 0 ? item.value : 0), 0)
  if (total <= 0) return []
  const circumference = 2 * Math.PI * radius
  let offset = 0
  return items
    .filter((item) => item.value > 0)
    .map((item) => {
      const length = (item.value / total) * circumference
      const arc = { ...item, fraction: item.value / total, dash: `${length} ${circumference - length}`, offset: -offset }
      offset += length
      return arc
    })
}

/** 'Mon 24' style label for a YYYY-MM-DD string (UTC, so it matches how the backend groups days). */
export function dayLabel(iso) {
  const d = new Date(`${iso}T00:00:00Z`)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleDateString(undefined, { day: 'numeric', month: 'short', timeZone: 'UTC' })
}

export function formatSince(iso) {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return null
  return d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })
}

/** Combine the four section results into one view state: loading | error | ready (per section). */
export function sectionStatus(entry) {
  if (!entry || entry.status === 'loading') return 'loading'
  return entry.status === 'error' ? 'error' : 'ready'
}

export const RANGES = [
  { days: 7, label: '7 days' },
  { days: 14, label: '14 days' },
]

/** The most recent `days` entries of the daily series. The backend sends 14 days; this only narrows what is drawn. */
export function lastDays(daily, days) {
  const rows = Array.isArray(daily) ? daily : []
  return days >= rows.length ? rows : rows.slice(rows.length - days)
}
