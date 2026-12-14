import { ApiError, documentsError } from './errors.js'

function body(result) {
  if (!result.ok) throw documentsError(result.status, result.body)
  if (result.body === null || typeof result.body !== 'object') {
    throw new ApiError({ kind: 'unexpected', message: `The server sent an unexpected response (HTTP ${result.status}).`, status: result.status })
  }
  return result.body
}

const list = (value) => (Array.isArray(value) ? value : [])

const text = (value) => (typeof value === 'string' ? value : '')
const obj = (value) => (value && typeof value === 'object' && !Array.isArray(value) ? value : {})

/** One finding with every list present. Findings saved before scope-aware classification simply have no matrix, confidence or history. */
export function normalizeFinding(f) {
  const x = obj(f)
  return {
    ...x,
    finding_id: text(x.finding_id),
    kind: text(x.kind),
    label: text(x.label),
    summary: text(x.summary) || text(x.explanation),
    explanation: text(x.explanation) || text(x.summary),
    confidence: x.confidence && typeof x.confidence === 'object' ? { level: text(x.confidence.level), basis: list(x.confidence.basis) } : null,
    missing_context: list(x.missing_context),
    matrix: x.matrix && typeof x.matrix === 'object' ? { columns: list(x.matrix.columns), rows: list(x.matrix.rows), note: text(x.matrix.note) } : null,
    model_summary: text(x.model_summary),
    signals: list(x.signals),
    evidence: list(x.evidence),
    claim_ids: list(x.claim_ids),
    corroborating_claim_ids: list(x.corroborating_claim_ids),
    history: list(x.history),
    origin: text(x.origin) || 'original',
    updated_in_round: Number.isInteger(x.updated_in_round) ? x.updated_in_round : null,
    is_new: x.is_new === true,
  }
}

/** The report, or the merged "current" view of it. Nothing is added: a missing section stays empty. */
export function normalizeReport(report) {
  const r = obj(report)
  return {
    question: text(r.question),
    scopes: list(r.scopes),
    outcome: typeof r.outcome === 'string' ? r.outcome : 'analysed',
    mode: r.mode === 'comprehensive' ? 'comprehensive' : 'fast',
    retrieval: obj(r.stats).retrieval && typeof obj(r.stats).retrieval === 'object' ? obj(r.stats).retrieval : null,
    model: typeof r.model === 'string' ? r.model : null,
    generatedAt: r.generated_at ?? null,
    disclaimer: text(r.disclaimer),
    counts: r.counts && typeof r.counts === 'object' ? r.counts : {},
    claims: list(r.claims),
    passages: list(r.passages),
    rejected: list(r.rejected_claims),
    stats: r.stats && typeof r.stats === 'object' ? r.stats : {},
    skipped: list(r.comparisons_skipped).length ? list(r.comparisons_skipped) : list(obj(r.stats).comparisons_skipped),
    notCompared: list(r.claims_not_compared).length ? list(r.claims_not_compared) : list(obj(r.stats).claims_not_compared),
    findings: list(r.findings).map(normalizeFinding),
    missing: list(r.missing_information),
    recommendations: list(r.recommendations),
    graph: { nodes: list(r.graph?.nodes), edges: list(r.graph?.edges) },
  }
}

/** One follow-up round as stored by the server. */
export function normalizeRound(round) {
  const r = obj(round)
  return {
    ...r,
    roundNo: Number.isInteger(r.round_no) ? r.round_no : 0,
    kind: text(r.kind),
    question: text(r.question),
    scopes: list(r.scopes),
    findingId: r.finding_id ?? null,
    focus: r.focus ?? null,
    outcome: text(r.outcome),
    explanation: text(r.explanation),
    createdAt: r.created_at ?? null,
    passages: list(r.passages),
    claims: list(r.claims),
    rejected: list(r.rejected_claims),
    error: r.error && typeof r.error === 'object' ? r.error : null,
    newFindings: list(r.new_findings).map(normalizeFinding),
    reevaluations: list(r.reevaluations),
    changes: list(r.conclusions_changed),
    gaps: list(r.gaps),
    alreadyKnown: Number.isFinite(r.already_known_passages) ? r.already_known_passages : 0,
  }
}

export function normalizeInvestigation(item) {
  const report = item?.report ? normalizeReport(item.report) : null
  const rounds = Array.isArray(item?.rounds) ? item.rounds.map(normalizeRound) : []
  // The view shown on screen: the original report with every round merged in. Older servers send no `current`, so fall back to the report.
  const merged = item?.current && report ? normalizeReport({ ...item.report, ...item.current, counts: { ...obj(item.report?.counts), ...obj(item.current?.counts) } }) : report
  return {
    id: String(item?.investigation_id ?? ''),
    title: typeof item?.title === 'string' ? item.title : 'Investigation',
    question: typeof item?.question === 'string' ? item.question : '',
    scopes: list(item?.scopes),
    saved: item?.saved === true,
    outcome: typeof item?.outcome === 'string' ? item.outcome : 'analysed',
    counts: item?.counts && typeof item.counts === 'object' ? item.counts : {},
    createdAt: item?.created_at ?? null,
    updatedAt: item?.updated_at ?? null,
    roundCount: Array.isArray(item?.rounds) ? item.rounds.length : Number.isFinite(item?.rounds) ? item.rounds : 0,
    report,
    rounds,
    view: merged,
  }
}

/** Administrator-only endpoints. The server builds every report; the browser sends only the question and collections. */
export function createInvestigationsApi(client) {
  const path = (id) => `/investigations/${encodeURIComponent(id)}`
  return {
    async run({ question, scopes, mode, signal }) {
      // A local model can need several minutes to read passages and compare claims.
      const result = body(await client.request('/investigations/run', { method: 'POST', json: mode === 'comprehensive' || mode === 'fast' ? { question, scopes, mode } : { question, scopes }, signal, timeout: 900000 }))
      return normalizeInvestigation(result.investigation)
    },
    async list({ q = '', signal } = {}) {
      const result = body(await client.request('/investigations', { query: { q: q.trim() || undefined }, signal }))
      return { items: list(result.investigations).map(normalizeInvestigation), total: Number.isFinite(result.total) ? result.total : 0 }
    },
    async get({ id, signal }) {
      return normalizeInvestigation(body(await client.request(path(id), { signal })).investigation)
    },
    /** Ask a follow-up. Only a question, collections and a pointer to a finding are sent; evidence is always found by the server. */
    async followUp({ id, question, scopes, findingId, focus, signal }) {
      const json = {}
      if (question && question.trim()) json.question = question.trim()
      if (scopes?.length) json.scopes = scopes
      if (findingId) json.finding_id = findingId
      if (focus) json.focus = focus
      const result = body(await client.request(`${path(id)}/follow-up`, { method: 'POST', json, signal, timeout: 900000 }))
      return { item: normalizeInvestigation(result.investigation), roundNo: result.round_no ?? null }
    },
    async save({ id, title, signal }) {
      return normalizeInvestigation(body(await client.request(`${path(id)}/save`, { method: 'POST', json: title ? { title } : {}, signal })).investigation)
    },
    async remove({ id, signal }) {
      body(await client.request(path(id), { method: 'DELETE', signal }))
    },
  }
}
