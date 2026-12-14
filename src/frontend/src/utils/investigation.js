// Pure helpers for Knowledge Investigation Mode (no React). Nothing here decides whether a finding is true.

export const KIND_META = {
  genuine_potential_contradiction: { label: 'Potential conflict', tone: 'danger', order: 0 },
  scope_difference: { label: 'Scope difference', tone: 'accent', order: 1 },
  exception_relationship: { label: 'Exception relationship', tone: 'info', order: 2 },
  temporal_difference: { label: 'Temporal difference', tone: 'warn', order: 3 },
  insufficient_evidence: { label: 'Insufficient evidence', tone: 'muted', order: 4 },
  apparent_agreement: { label: 'Apparent agreement', tone: 'ok', order: 5 },
}

/** Reports saved before scope-aware classification use older names. They keep their stored label; only styling is shared. */
export const KIND_ALIASES = {
  possible_contradiction: 'genuine_potential_contradiction',
  possibly_outdated: 'temporal_difference',
  possible_exception: 'exception_relationship',
}

export const ISSUE_KINDS = ['genuine_potential_contradiction', 'scope_difference', 'exception_relationship', 'temporal_difference', 'insufficient_evidence']

export function canonicalKind(kind) {
  return KIND_ALIASES[kind] ?? kind
}

export function kindLabel(kind) {
  return KIND_META[canonicalKind(kind)]?.label ?? 'Finding'
}

/** Findings split into the report's two sections: issues to review, and agreeing evidence. Order is stable. */
export function splitFindings(findings) {
  const order = (f) => KIND_META[canonicalKind(f.kind)]?.order ?? 9
  const sorted = [...(findings ?? [])].sort((a, b) => order(a) - order(b))
  return { issues: sorted.filter((f) => ISSUE_KINDS.includes(canonicalKind(f.kind))), agreements: sorted.filter((f) => canonicalKind(f.kind) === 'apparent_agreement') }
}

export const CONFIDENCE_TEXT = { high: 'High confidence', medium: 'Medium confidence', low: 'Low confidence' }
export const RELATION_TEXT = { same: 'Same wording', different: 'Different', unknown: 'Not stated' }

/** The conditions a person can ask a follow-up to look for. They match the server's list. */
export const FOCUS_OPTIONS = [
  { id: 'population', label: 'Who it applies to' },
  { id: 'subject', label: 'Course or subject' },
  { id: 'context', label: 'Exam or eligibility context' },
  { id: 'exceptions', label: 'Exceptions or exemptions' },
  { id: 'documentation', label: 'Documentation required' },
  { id: 'authority', label: 'Issuing authority' },
  { id: 'effective', label: 'Effective date or revision' },
]

export const ROUND_KIND_TEXT = {
  refined_search: 'Refined search',
  finding_question: 'Question about a finding',
  missing_condition: 'Search for a missing condition',
  expanded_collections: 'Expanded to more collections',
}

export const ROUND_OUTCOME_TEXT = {
  new_evidence: 'New evidence found.',
  partial: 'New evidence found, with gaps.',
  no_new_evidence: 'No new evidence. Every relevant passage was already part of this investigation.',
  no_relevant_passages: 'No relevant passages were found, so nothing was inferred.',
  no_claims_confirmed: 'Passages were retrieved, but no claim in them could be confirmed with a quote found word for word. The passages and the rejected proposals are shown below.',
  extraction_failed: 'Passages were retrieved, but the model could not analyse them. The passages are kept below; asking again will analyse them.',
}

/** What kind of statement a claim is, as classified by fixed rules over its own words. Claims from older reports have none. */
export const CLAIM_TYPE_TEXT = {
  threshold: 'Numeric requirement', eligibility: 'Eligibility rule', exception: 'Exception or exemption', deadline: 'Deadline or time limit',
  procedure: 'Procedure', applicability: 'Applicability statement', other: 'Other statement',
}

/** Which check turned a proposed claim down. */
export const REJECT_STAGE_TEXT = { quote_check: 'Quote check', rule_check: 'Wording check', model_check: 'Second model check' }

/** One plain sentence on how an accepted claim was checked. It never says the claim is proven or true. */
export function supportText(claim) {
  const s = claim?.support
  if (!s || typeof s !== 'object') return null
  if (s.rules !== 'passed') return null
  if (s.model === 'disagreed') return 'Its wording was compared with the quoted sentence by fixed rules, which found it matches. A second model check disagreed, so read the quote yourself.'
  const model = s.model === 'supported' ? ', and a second model check agreed' : s.model === 'not_run' ? '. The second model check was not run' : ''
  return `Its wording was compared with the quoted sentence by fixed rules${model}.`
}

export function whereText(evidence) {
  const page = evidence.page_number ? `, page ${evidence.page_number}` : ''
  return `${evidence.filename}${page}`
}

export function scopeLabel(id) {
  return String(id ?? '').replace(/_/g, ' ')
}

/** Claims grouped by document, in the order the documents first appear. */
export function claimsByDocument(claims) {
  const groups = new Map()
  for (const claim of claims ?? []) {
    if (!groups.has(claim.document_id)) groups.set(claim.document_id, { documentId: claim.document_id, filename: claim.filename, scope: claim.knowledge_scope, claims: [] })
    groups.get(claim.document_id).claims.push(claim)
  }
  return [...groups.values()]
}

/**
 * Three columns: documents, claims, findings. Rows are spaced evenly in each column, and claims are ordered by their
 * document so edges from a document stay short. Returns node positions and the canvas size.
 */
export function layoutGraph(graph, { rowHeight = 64, width = 880, pad = 36 } = {}) {
  const nodes = graph?.nodes ?? []
  const columns = { document: [], claim: [], finding: [] }
  for (const node of nodes) columns[node.type]?.push(node)
  const docIndex = new Map(columns.document.map((node, i) => [node.id, i]))
  const owner = new Map()
  for (const edge of graph?.edges ?? []) if (edge.relation === 'states') owner.set(edge.target, edge.source)
  columns.claim.sort((a, b) => (docIndex.get(owner.get(a.id)) ?? 0) - (docIndex.get(owner.get(b.id)) ?? 0))
  const rows = Math.max(1, ...Object.values(columns).map((list) => list.length))
  const height = pad * 2 + rows * rowHeight
  const x = { document: pad + 70, claim: width / 2, finding: width - pad - 70 }
  const positions = {}
  for (const [type, list] of Object.entries(columns)) {
    const span = list.length * rowHeight
    list.forEach((node, i) => {
      positions[node.id] = { x: x[type], y: pad + (height - pad * 2 - span) / 2 + i * rowHeight + rowHeight / 2 }
    })
  }
  return { positions, width, height }
}

/** The node, its neighbours, and the edges between them: what lights up when a node is selected. */
export function neighbourhood(graph, id) {
  const ids = new Set([id])
  const edgeKeys = new Set()
  const edges = graph?.edges ?? []
  // Selecting a document or finding lights its claims; selecting a claim lights its document and findings.
  for (const edge of edges) {
    if (edge.source === id || edge.target === id) {
      ids.add(edge.source)
      ids.add(edge.target)
      edgeKeys.add(`${edge.source}>${edge.target}`)
    }
  }
  // For a finding, also show the documents its claims come from.
  const node = (graph?.nodes ?? []).find((n) => n.id === id)
  if (node?.type === 'finding') {
    for (const edge of edges) {
      if (edge.relation === 'states' && ids.has(edge.target)) {
        ids.add(edge.source)
        edgeKeys.add(`${edge.source}>${edge.target}`)
      }
    }
  }
  return { ids, edgeKeys }
}

export function shorten(text, limit = 44) {
  const t = String(text ?? '').replace(/\s+/g, ' ').trim()
  return t.length <= limit ? t : `${t.slice(0, limit - 1).trimEnd()}…`
}

export const OUTCOME_TEXT = {
  analysed: 'Analysis finished.',
  partial: 'Analysis finished with gaps. See Missing information.',
  no_evidence: 'No evidence could be confirmed, so nothing was compared.',
}

export const PASSAGE_STATUS_TEXT = {
  claims_confirmed: 'Claims confirmed from this passage',
  no_claims_confirmed: 'Analysed: no claim could be confirmed',
  not_analysed_model_failed: 'Not analysed: the model call failed',
  not_analysed_too_long: 'Not analysed: too long for the model',
  not_relevant: 'Not read: the passage does not mention what the question asks about',
  partly_analysed: 'Partly analysed: some parts of this long passage could not be read',
  not_analysed_source_unavailable: 'Not analysed: the passage changed or was removed after it was found',
  not_analysed: 'Not analysed',
  not_recorded: 'Analysis status not recorded for this older report',
}

const squash = (text) => String(text ?? '').replace(/\s+/g, ' ').trim()

/**
 * Split passage text around the exact quotes of its claims so they can be marked. Quotes were validated with spacing
 * collapsed, so each is matched here as words separated by any whitespace. A quote that is not found marks nothing.
 */
export function highlightSegments(text, quotes) {
  const source = String(text ?? '')
  const spans = []
  for (const quote of quotes ?? []) {
    const words = squash(quote).split(' ').filter(Boolean).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
    if (!words.length) continue
    const match = new RegExp(words.join('\\s+'), 'i').exec(source)
    if (match) spans.push([match.index, match.index + match[0].length])
  }
  spans.sort((a, b) => a[0] - b[0])
  const merged = []
  for (const span of spans) {
    const last = merged[merged.length - 1]
    if (last && span[0] <= last[1]) last[1] = Math.max(last[1], span[1])
    else merged.push([...span])
  }
  const out = []
  let at = 0
  for (const [from, to] of merged) {
    if (from > at) out.push({ text: source.slice(at, from), mark: false })
    out.push({ text: source.slice(from, to), mark: true })
    at = to
  }
  if (at < source.length) out.push({ text: source.slice(at), mark: false })
  return out.length ? out : [{ text: source, mark: false }]
}

export function quoteInPassage(quote, text) {
  return Boolean(text) && squash(text).toLowerCase().includes(squash(quote).toLowerCase())
}

/**
 * The supporting evidence, grouped by source document: every retrieved passage in full, the claims confirmed from it, and the
 * proposals rejected for it. Claims or rejections whose passage is not listed (older reports) go to the document's `loose` lists.
 */
export function evidenceByDocument({ passages = [], claims = [], rejected = [] }) {
  const docs = new Map()
  const doc = (id, filename, scope) => {
    if (!docs.has(id)) docs.set(id, { documentId: id, filename: filename ?? 'Unknown document', scope, passages: [], loose: [], looseRejected: [] })
    return docs.get(id)
  }
  const byChunk = new Map()
  for (const p of passages) {
    const entry = { ...p, claims: [], rejected: [] }
    byChunk.set(p.chunk_id, entry)
    doc(p.document_id, p.filename, p.knowledge_scope).passages.push(entry)
  }
  for (const c of claims) {
    const entry = byChunk.get(c.chunk_id)
    if (entry) entry.claims.push(c)
    else doc(c.document_id, c.filename, c.knowledge_scope).loose.push(c)
  }
  for (const r of rejected) {
    const entry = byChunk.get(r.chunk_id)
    if (entry) entry.rejected.push(r)
    else if (r.chunk_id || r.filename) doc(r.document_id ?? r.filename, r.filename, r.knowledge_scope).looseRejected.push(r)
  }
  for (const d of docs.values()) {
    for (const p of d.passages) p.status = p.analysis_status ?? (p.claims.length ? 'claims_confirmed' : 'not_recorded')
    d.counts = { passages: d.passages.length, claims: d.passages.reduce((n, p) => n + p.claims.length, d.loose.length), rejected: d.passages.reduce((n, p) => n + p.rejected.length, d.looseRejected.length) }
  }
  return [...docs.values()]
}

export const MODE_TEXT = {
  fast: 'Fast: reads the strongest passages of each collection (a bounded number).',
  comprehensive: 'Comprehensive: reads every passage the index finds relevant, up to the stated limits. It can take several minutes.',
}

/** One honest line of counters from the report's retrieval record, or '' for an older report that has none. */
export function retrievalText(retrieval) {
  if (!retrieval || typeof retrieval !== 'object') return ''
  const n = (k) => (Number.isFinite(retrieval[k]) ? retrieval[k] : 0)
  const parts = [`${n('passages_retrieved')} relevant passages found`, `${n('passages_selected')} selected`, `${n('passages_evaluated')} analysed`]
  if (n('passages_skipped')) parts.push(`${n('passages_skipped')} not read`)
  if (n('passages_failed')) parts.push(`${n('passages_failed')} could not be analysed`)
  return parts.join(' · ')
}

// ----------------------------------------------------------------------------- report presentation (display only; no finding is created, dropped or reclassified here)

export const STATUS_TEXT = { analysed: 'Complete', partial: 'Complete, with gaps', no_evidence: 'No evidence confirmed', failed: 'Comparison not completed' }
const CONFIDENCE_RANK = { high: 0, medium: 1, low: 2 }
const capital = (text) => (text ? text.charAt(0).toUpperCase() + text.slice(1) : text)

export function claimIndex(claims) {
  return new Map((claims ?? []).map((c) => [c.claim_id, c]))
}

/** The first one or two sentences of a text, and whatever follows them. Nothing is cut off: `rest` is shown inside the opened finding. */
export function leadSentences(text, count = 2) {
  const t = String(text ?? '').trim()
  const parts = t.match(/[^.!?]+[.!?]+(?:["')\]]+)?(?=\s|$)|[^.!?]+$/g) ?? [t]
  const lead = parts.slice(0, count).join('').trim()
  return { lead, rest: t.slice(lead.length).trim() }
}

/**
 * What a finding compares, read only from its own stored comparison table and claims: a subject ("Attendance requirement"), and one value per
 * compared claim with the document it came from. Without a table, the subject is the classification and the values are the claims' own words.
 */
export function issueOf(finding, claimsById = new Map()) {
  const rows = finding.matrix?.rows ?? []
  const columns = finding.matrix?.columns ?? []
  const filled = (row) => row.cells.filter(Boolean).length >= 2
  const row = rows.find((r) => r.field === 'requirement' && filled(r)) || rows.find((r) => r.relation === 'different' && filled(r)) || null
  const topic = finding.claim_ids.map((id) => claimsById.get(id)?.topic).find(Boolean) || ''
  let values = []
  if (row) {
    values = row.cells.map((cell, i) => (cell ? { text: cell.text, source: columns[i]?.filename ?? '' } : null)).filter(Boolean)
  }                                                                  // without a comparison table nothing is lifted out of the claims: the opened finding lists them in full
  const subject = row ? (row.field === 'requirement' ? (topic ? `${capital(topic)} requirement` : 'Requirement') : row.label) : (topic ? capital(topic) : kindLabel(finding.kind))
  const same = values.length > 1 && new Set(values.map((v) => v.text.toLowerCase())).size === 1
  return { subject, values, same, signature: row ? [finding.kind && canonicalKind(finding.kind), subject, ...values.map((v) => v.text.toLowerCase()).sort()].join('|') : null }
}

/**
 * Findings that state the same issue (same classification, same subject, same compared values) become one group: the first (most confident)
 * finding is the parent and the others are related comparisons. Every finding stays in exactly one group; no classification changes.
 */
export function groupFindings(findings, claimsById = new Map()) {
  const groups = []
  const bySignature = new Map()
  const ranked = [...findings].sort((a, b) => (CONFIDENCE_RANK[a.confidence?.level] ?? 3) - (CONFIDENCE_RANK[b.confidence?.level] ?? 3))
  const rankOf = new Map(ranked.map((f, i) => [f.finding_id, i]))
  for (const finding of findings) {
    const { signature } = issueOf(finding, claimsById)
    const existing = signature && bySignature.get(signature)
    if (existing) { existing.members.push(finding); continue }
    const group = { key: finding.finding_id, members: [finding] }
    groups.push(group)
    if (signature) bySignature.set(signature, group)
  }
  return groups.map((g) => {
    const members = [...g.members].sort((a, b) => rankOf.get(a.finding_id) - rankOf.get(b.finding_id))
    return { key: g.key, parent: members[0], related: members.slice(1), count: members.length }
  })
}

/** The executive summary, derived from the report's own counts and findings. */
export function summaryOf(report) {
  const claimsById = claimIndex(report.claims)
  const { issues, agreements } = splitFindings(report.findings)
  const failure = Boolean(report.stats?.comparison_failure)
  const status = failure ? 'failed' : report.outcome in STATUS_TEXT ? report.outcome : 'analysed'
  const tally = {}
  for (const f of issues) tally[canonicalKind(f.kind)] = (tally[canonicalKind(f.kind)] ?? 0) + 1
  const groups = groupFindings(issues, claimsById)
  const headlines = groups.slice(0, 3).map(({ parent, count }) => {
    const issue = issueOf(parent, claimsById)
    return { id: parent.finding_id, kind: canonicalKind(parent.kind), label: parent.label || kindLabel(parent.kind), subject: issue.subject, values: issue.values.map((v) => v.text), count, confidence: parent.confidence?.level ?? null }
  })
  const c = report.counts ?? {}
  const retrieval = report.retrieval
  return {
    status, statusText: STATUS_TEXT[status], issues: issues.length, agreements: agreements.length, issueGroups: groups.length, tally, headlines,
    passages: Number.isFinite(retrieval?.passages_evaluated) ? retrieval.passages_evaluated : (c.passages ?? 0), claims: c.claims ?? 0, documents: c.documents ?? 0,
  }
}

/** One sentence naming how many of each classification there are. */
export function tallyText(tally) {
  const parts = Object.entries(tally).sort((a, b) => (KIND_META[a[0]]?.order ?? 9) - (KIND_META[b[0]]?.order ?? 9)).map(([kind, n]) => `${n} ${kindLabel(kind).toLowerCase()}${n === 1 ? '' : 's'}`)
  return parts.join(', ')
}

/** The conditions that findings report as not stated, each listed once with the findings it affects. */
export function unknownsOf(findings) {
  const map = new Map()
  for (const f of findings ?? []) {
    for (const m of f.missing_context ?? []) {
      if (!map.has(m.field)) map.set(m.field, { field: m.field, label: m.label, detail: m.detail, findings: [] })
      map.get(m.field).findings.push(f.finding_id)
    }
  }
  return [...map.values()]
}

/** Recommendations with identical wording are shown once, with every finding they apply to. */
export function groupRecommendations(recs) {
  const map = new Map()
  for (const r of recs ?? []) {
    const key = r.text
    if (!map.has(key)) map.set(key, { text: r.text, ids: [] })
    if (r.finding_id) map.get(key).ids.push(r.finding_id)
  }
  return [...map.values()]
}

export const MODE_LABEL = { fast: 'Fast', comprehensive: 'Comprehensive' }
