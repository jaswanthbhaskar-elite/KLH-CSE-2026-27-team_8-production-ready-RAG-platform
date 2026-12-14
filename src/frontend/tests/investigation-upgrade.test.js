import assert from 'node:assert/strict'
import test, { after } from 'node:test'

import { MemoryRouter } from 'react-router-dom'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

import { createClient } from '../src/api/client.js'
import { createInvestigationsApi, normalizeInvestigation, normalizeFinding, normalizeReport } from '../src/api/investigations.js'
import { canonicalKind, evidenceByDocument, highlightSegments, ISSUE_KINDS, KIND_META, kindLabel, splitFindings } from '../src/utils/investigation.js'
import { fakeFetch, fakeResponse } from './helpers.js'
import { closeRenderer, load, render } from './render.js'

after(closeRenderer)

const ID = '33333333-3333-4333-8333-333333333333'
const ev = (id, file, quote) => ({ claim_id: id, document_id: `d-${id}`, filename: file, knowledge_scope: 'course_materials', chunk_id: `k${id}`, page_number: null, quote, source_available: true })
const MATRIX = {
  columns: [{ claim_id: 'C1', filename: 'a.txt', page_number: null, knowledge_scope: 'course_materials', quote: 'at least 75 percent attendance', uploaded_on: '2026-01-02' },
    { claim_id: 'C2', filename: 'b.txt', page_number: 3, knowledge_scope: 'academic_regulations', quote: 'at least 65 percent attendance', uploaded_on: null }],
  rows: [{ field: 'population', label: 'Applies to', cells: [{ text: 'postgraduate scholars', quote_check: 'exact_match', supplemented_from: 'C3' }, { text: 'undergraduate cadets', quote_check: 'exact_match' }], relation: 'different' },
    { field: 'requirement', label: 'Requirement', cells: [{ text: '75 percent' }, { text: '65 percent' }], relation: 'different' },
    { field: 'exceptions', label: 'Exceptions', cells: [null, { text: 'medical certificate' }], relation: 'one_sided' },
    { field: 'effective', label: 'Effective date', cells: [null, null], relation: 'unknown' }],
  note: 'Cells hold only text found in the quoted passages.',
}
const finding = (kind, extra = {}) => ({ finding_id: 'F1', kind, label: KIND_META[kind]?.label ?? 'Possible contradiction', summary: 's', explanation: `Explanation for ${kind}.`, claim_ids: ['C1', 'C2'],
  confidence: { level: 'medium', basis: ['Scope not fully stated.', 'No matching effective dates.'] }, missing_context: [{ field: 'effective', label: 'Effective date', detail: 'Neither passage states one.' }],
  matrix: MATRIX, evidence: [ev('C1', 'a.txt', 'at least 75 percent attendance'), ev('C2', 'b.txt', 'at least 65 percent attendance')], signals: [], model_summary: 'Looks different.', classification_version: 2, ...extra })
const report = (findings, extra = {}) => ({ question: 'q', scopes: ['course_materials'], outcome: 'analysed', counts: {}, claims: [], findings, graph: { nodes: [], edges: [] }, missing_information: [], recommendations: [], ...extra })

async function inRouter(path, props, name = 'default') {
  const mod = await load(path)
  return renderToStaticMarkup(createElement(MemoryRouter, null, createElement(mod[name], props)))
}
const view = (r) => normalizeInvestigation({ investigation_id: ID, report: r, rounds: [] }).view

test('every classification has its own label and styling class', async () => {
  for (const kind of Object.keys(KIND_META)) {
    const html = await inRouter('/src/components/investigations/ReportView.jsx', { report: view(report([finding(kind)])) })
    assert.ok(html.includes(`inv-finding--${kind}`), kind)
    assert.ok(html.includes(KIND_META[kind].label), kind)
  }
  assert.equal(new Set(Object.values(KIND_META).map((m) => m.label)).size, 6)
  assert.deepEqual(ISSUE_KINDS.length, 5)
})

test('finding card: matrix side by side, confidence basis, missing context, exact quotes, model wording kept apart', async () => {
  const html = await inRouter('/src/components/investigations/ReportView.jsx', { report: view(report([finding('scope_difference')])) })
  assert.match(html, /Comparison of C1 and C2/)
  assert.match(html, /postgraduate scholars/)
  assert.match(html, /undergraduate cadets/)
  assert.match(html, /from another passage of the same document \(C3\); not confirmed to apply to this claim/)
  assert.match(html, /Not stated in the passage/)
  assert.match(html, /inv-rel--different/)
  assert.match(html, /Medium confidence/)
  assert.match(html, /No matching effective dates\./)
  assert.ok(!html.includes('Not stated in the passages'))                                     // replaced by one "Information not established" section
  assert.match(html, /Information not established/)
  assert.match(html, /Neither passage states one\./)
  assert.match(html, /Not established here:<\/strong> Effective date\./)
  assert.match(html, /Model&#x27;s wording \(proposed, not checked\):<\/strong> Looks different\./)
  assert.ok(!html.includes('<th scope="row">Effective date</th>'))                           // a row nobody states is left out; the missing-context box says so
  assert.ok(html.includes('<th scope="row">Exceptions</th>'))
  assert.equal((html.match(/<details class="inv-more"/g) ?? []).length, 1)                    // the finding's evidence is one collapsed section, still fully in the page
  assert.match(html, /<span>View evidence<\/span>/)
  assert.match(html, /<blockquote class="inv-quote">at least 75 percent attendance<\/blockquote>/)
  assert.ok(!/verified/i.test(html))
})

test('new and updated findings are tagged, and earlier conclusions stay visible', async () => {
  const f = finding('scope_difference', { is_new: false, updated_in_round: 1, history: [
    { round_no: 0, label: 'Insufficient evidence', confidence: 'low' }, { round_no: 1, label: 'Scope difference', confidence: 'medium', reasons: ['New passages state who it applies to.'] }] })
  const fresh = finding('insufficient_evidence', { finding_id: 'F2', is_new: true, origin: 'round-2' })
  const html = await inRouter('/src/components/investigations/ReportView.jsx', { report: view(report([f, fresh])) })
  assert.match(html, /Updated in follow-up 1/)
  assert.match(html, /New in follow-up 2/)
  assert.match(html, /Original report:<\/strong> Insufficient evidence \(low confidence\)/)
  assert.match(html, /New passages state who it applies to\./)
})

test('reports saved before the upgrade still render with their stored label and styling', async () => {
  const legacy = { finding_id: 'F1', kind: 'possible_contradiction', label: 'Possible contradiction', summary: 'Old summary.', claim_ids: ['C1'], evidence: [ev('C1', 'a.txt', 'quote one')], signals: [] }
  const n = normalizeFinding(legacy)
  assert.equal(n.matrix, null)
  assert.equal(n.confidence, null)
  assert.deepEqual([n.history, n.missing_context], [[], []])
  const html = await inRouter('/src/components/investigations/ReportView.jsx', { report: view(report([legacy])) })
  assert.match(html, /Possible contradiction/)
  assert.match(html, /Old summary\./)
  assert.match(html, /inv-finding--genuine_potential_contradiction/)
  assert.match(html, /Proposed by the model/)
  assert.ok(!html.includes('inv-matrix'))
  assert.equal(canonicalKind('possibly_outdated'), 'temporal_difference')
  assert.equal(kindLabel('possible_exception'), 'Exception relationship')
  assert.deepEqual(splitFindings([legacy, finding('apparent_agreement', { finding_id: 'F2' })]).issues.map((x) => x.finding_id), ['F1'])
})

test('API: follow-up sends only a question, collections, a finding id and a focus, and returns the updated investigation', async () => {
  const fetchImpl = fakeFetch(() => fakeResponse(200, { round_no: 1, investigation: { investigation_id: ID, title: 'T', report: report([finding('insufficient_evidence')]),
    rounds: [{ round_no: 1, kind: 'refined_search', outcome: 'new_evidence', passages: [], claims: [] }], current: { ...report([finding('scope_difference', { updated_in_round: 1 })]), counts: { rounds: 1 } } } }))
  const api = createInvestigationsApi(createClient({ baseUrl: '/api', fetchImpl, getCsrfToken: () => 'csrf' }))
  const result = await api.followUp({ id: ID, question: '  Who does it apply to?  ', scopes: ['course_materials', 'research_documents'], findingId: 'F1', focus: 'population',
    claims: [{ quote: 'forged' }] })
  assert.deepEqual(JSON.parse(fetchImpl.calls[0].init.body), { question: 'Who does it apply to?', scopes: ['course_materials', 'research_documents'], finding_id: 'F1', focus: 'population' })
  assert.match(fetchImpl.calls[0].url, new RegExp(`/investigations/${ID}/follow-up$`))
  assert.equal(result.roundNo, 1)
  assert.equal(result.item.rounds.length, 1)
  assert.equal(result.item.report.findings[0].kind, 'insufficient_evidence')       // the original stays as it was
  assert.equal(result.item.view.findings[0].kind, 'scope_difference')              // the merged view shows the update
  assert.ok(JSON.stringify(fetchImpl.calls[0].init.headers).toLowerCase().includes('csrf'))
  const bare = fakeFetch(() => fakeResponse(200, { investigation: { investigation_id: ID } }))
  await createInvestigationsApi(createClient({ baseUrl: '/api', fetchImpl: bare, getCsrfToken: () => 'c' })).followUp({ id: ID, findingId: 'F2' })
  assert.deepEqual(JSON.parse(bare.calls[0].init.body), { finding_id: 'F2' })
  const refused = fakeFetch(() => fakeResponse(409, { status: 'refused', error_code: 'round_limit', reason: 'Too many follow-ups.', trace_id: 't' }))
  await assert.rejects(createInvestigationsApi(createClient({ baseUrl: '/api', fetchImpl: refused, getCsrfToken: () => 'c' })).followUp({ id: ID, question: 'a question here' }), (e) => e.status === 409 && e.code === 'round_limit')
})

test('list items report their follow-up count whether the server sends a number or a list', () => {
  assert.equal(normalizeInvestigation({ investigation_id: ID, rounds: 3 }).roundCount, 3)
  assert.equal(normalizeInvestigation({ investigation_id: ID, rounds: [{}, {}] }).roundCount, 2)
  assert.equal(normalizeInvestigation({ investigation_id: ID }).roundCount, 0)
})

const round = (extra) => ({ roundNo: 1, kind: 'refined_search', question: 'Who does it apply to?', scopes: ['course_materials'], findingId: null, focus: null, outcome: 'new_evidence', explanation: 'Found 2 new passage(s).',
  createdAt: '2026-12-05T10:00:00Z', passages: [{ chunk_id: 'p1', filename: 'a.txt', page_number: 2, knowledge_scope: 'course_materials', text: 'These rules apply to postgraduate scholars only.' }],
  claims: [{ claim_id: 'C3', claim: 'Rules apply to scholars.', quote: 'apply to postgraduate scholars', filename: 'a.txt', page_number: 2 }], newFindings: [],
  changes: [{ finding_id: 'F1', from: { label: 'Insufficient evidence', confidence: 'low' }, to: { label: 'Scope difference', confidence: 'medium' }, why: 'Reclassified because the new passages state who it applies to.' }], ...extra })

test('history: the original is kept, each round shows what was asked, found and changed, and no-evidence rounds say so', async () => {
  const rep = view(report([finding('scope_difference')], { generated_at: '2026-12-05T09:00:00Z' }))
  const html = await inRouter('/src/components/investigations/InvestigationHistory.jsx', { report: rep, rounds: [round(), round({ roundNo: 2, outcome: 'no_new_evidence', passages: [], claims: [], changes: [], question: 'Again?' })] })
  assert.match(html, /Original report/)
  assert.match(html, /Kept exactly as first made/)
  assert.match(html, /Follow-up 1: Refined search/)
  assert.match(html, /<strong>Asked:<\/strong> Who does it apply to\?/)
  assert.match(html, /1 new passage · 1 validated claim · 0 rejected proposals/)
  assert.match(html, /<a href="#passage-p1">a\.txt, page 2<\/a>/)                                  // each passage links to its full text in Supporting evidence
  assert.match(html, /Conclusions that changed/)
  assert.match(html, /Insufficient evidence \(low\)[\s\S]*Scope difference \(medium\)/)
  assert.match(html, /Reclassified because the new passages state who it applies to\./)
  assert.match(html, /No new evidence\. Every relevant passage was already part of this investigation\./)
  assert.ok(!html.includes('blockquote'))                                                       // the text itself is shown once, in Supporting evidence
  const none = await inRouter('/src/components/investigations/InvestigationHistory.jsx', { report: rep, rounds: [round({ outcome: 'no_relevant_passages', passages: [], claims: [], changes: [] })] })
  assert.match(none, /No relevant passages were found, so nothing was inferred\./)
})

test('history: a model failure says so, and its passages stay linked', async () => {
  const failed = round({ outcome: 'extraction_failed', claims: [], changes: [], rejected: [], error: { code: 'ollama_unavailable', reason: 'The local model service is not reachable.' },
    passages: [{ chunk_id: 'chunk-cccc-0003', filename: 'rules.pdf', page_number: 2, knowledge_scope: 'academic_regulations', analysis_status: 'not_analysed_model_failed', text: 'Condonation may be granted.' }] })
  const html = await inRouter('/src/components/investigations/InvestigationHistory.jsx', { report: view(report([])), rounds: [failed] })
  assert.match(html, /Model error: The local model service is not reachable\./)
  assert.match(html, /Not analysed: the model call failed/)
  assert.match(html, /href="#passage-chunk-cccc-0003"/)
})

// ------------------------------------------------------------------ supporting evidence

const P1 = 'Section 4.\nEvery student must maintain at least 75 percent attendance in each course.\nLate arrivals are recorded.'
const passages = [
  { chunk_id: 'k1', document_id: 'd1', filename: 'handbook.pdf', knowledge_scope: 'course_materials', page_number: 7, score: 0.9123, rank: 1, analysis_status: 'claims_confirmed', text: P1, origin: 'original' },
  { chunk_id: 'k2', document_id: 'd1', filename: 'handbook.pdf', knowledge_scope: 'course_materials', page_number: 8, score: 0.4, rank: 2, analysis_status: 'no_claims_confirmed', text: 'Library opening hours are posted weekly.', origin: 'original' },
  { chunk_id: 'k3', document_id: 'd2', filename: 'regulations.pdf', knowledge_scope: 'academic_regulations', page_number: null, score: 0.3, rank: 3, analysis_status: 'no_claims_confirmed', text: 'Condonation may be granted by the Dean.', origin: 'round-1' },
]
const evClaims = [{ claim_id: 'C1', claim: 'Students need 75 percent attendance.', quote: 'at least 75 percent attendance in each course', document_id: 'd1', filename: 'handbook.pdf', knowledge_scope: 'course_materials', chunk_id: 'k1', page_number: 7, origin: 'original' }]
const evRejected = [{ claim: 'Attendance is optional', reason_code: 'quote_not_found', reason: 'The quote was not found word for word in the retrieved passage, so the claim was not accepted.', proposed_quote: 'Attendance is optional for all students.', chunk_id: 'k3', filename: 'regulations.pdf', origin: 'round-1' }]
const evidence = () => inRouter('/src/components/investigations/SupportingEvidence.jsx', { passages, claims: evClaims, rejected: evRejected })

test('supporting evidence: passages are grouped by document, collapsible, and still present in full', async () => {
  const html = await evidence()
  assert.equal((html.match(/<details class="inv-doc__fold"/g) ?? []).length, 2)                // each document opens to its passages; the text is in the page either way
  const first = html.indexOf('>handbook.pdf<'), second = html.indexOf('>regulations.pdf<')
  assert.ok(first > 0 && second > first)
  assert.equal((html.match(/class="inv-doc"/g) ?? []).length, 2)                                // handbook.pdf's two passages are under one heading
  assert.equal((html.match(/>handbook\.pdf</g) ?? []).length, 1)
  assert.match(html, /inv-chip--scope">course materials</)
  assert.match(html, /2 passages · 1 claim/)
  assert.match(html, /Passage 1, page 7/)
  assert.match(html, /Passage 2, page 8/)
  assert.match(html, /result 1 · relevance 0\.912/)
  for (const full of ['Section 4.', 'Late arrivals are recorded.', 'Library opening hours are posted weekly.', 'Condonation may be granted by the Dean.']) assert.ok(html.includes(full), full)
  assert.match(html, /<div class="inv-pass__text" tabindex="0" role="region" aria-label="Full text of handbook\.pdf, passage 1">/)   // keyboard-scrollable
  assert.match(html, /id="passage-k1"/)
})

test('supporting evidence: the claims sit under their own passage, apart from the source text, with exact quote and validation', async () => {
  const html = await evidence()
  const passage1 = html.slice(html.indexOf('id="passage-k1"'), html.indexOf('id="passage-k2"'))
  assert.match(passage1, /<mark>at least 75 percent attendance in each course<\/mark>/)                // the quoted words are marked inside the full text
  assert.match(passage1, /Claims from this passage/)
  assert.ok(passage1.indexOf('inv-pass__text') < passage1.indexOf('Claims from this passage'))
  assert.match(passage1, /Exact quote<\/p><blockquote class="inv-quote">at least 75 percent attendance in each course<\/blockquote>/)
  assert.match(passage1, /Validated: this quote appears word for word in the passage above\./)
  assert.ok(!passage1.includes('Rejected proposals'))
  const passage2 = html.slice(html.indexOf('id="passage-k2"'), html.indexOf('id="passage-k3"'))
  assert.match(passage2, /No claim was taken from this passage\./)
  assert.match(passage2, /Analysed: no claim could be confirmed/)
})

test('supporting evidence: a rejected proposal shows why, never as a claim, and the retrieved passage stays', async () => {
  const html = await evidence()
  const passage3 = html.slice(html.indexOf('id="passage-k3"'))
  assert.match(passage3, /Condonation may be granted by the Dean\./)
  assert.match(passage3, /New in follow-up 1/)
  assert.match(passage3, /Rejected proposals/)
  assert.match(passage3, /inv-claimrow--rejected/)
  assert.match(passage3, /“Attendance is optional”/)
  assert.match(passage3, /<q class="inv-proposed">Attendance is optional for all students\.<\/q>/)
  assert.match(passage3, /<strong>Rejected:<\/strong> The quote was not found word for word/)
  assert.ok(!passage3.includes('Claims from this passage') && !passage3.includes('Validated:'))
  assert.match(html, /2 passages · 1 claim|1 passage · 0 claims · 1 rejected/)
})

test('supporting evidence: older reports without passage text still show their claims and say the text was not saved', async () => {
  const html = await inRouter('/src/components/investigations/SupportingEvidence.jsx', { passages: [], claims: evClaims.map((c) => ({ ...c, chunk_id: 'gone' })), rejected: [] })
  assert.match(html, /The passage text for these items was not saved\. Their quotes are kept\./)
  assert.match(html, /at least 75 percent attendance in each course/)
  assert.match(html, /Validated when the report was made/)
  const empty = await inRouter('/src/components/investigations/SupportingEvidence.jsx', { passages: [], claims: [], rejected: [] })
  assert.match(empty, /No passages were retrieved, so there is no evidence to show\./)
  const restored = await inRouter('/src/components/investigations/SupportingEvidence.jsx', { passages: [{ ...passages[1], text_source: 'current_document' }], claims: [], rejected: [] })
  assert.match(restored, /text is read from the document as it is now/)
  const noText = await inRouter('/src/components/investigations/SupportingEvidence.jsx', { passages: [{ ...passages[1], text: undefined }], claims: [], rejected: [] })
  assert.match(noText, /was not saved and its document is no longer available/)
})

test('highlightSegments marks quotes across line breaks and ignores quotes that are not there', () => {
  const parts = highlightSegments(P1, ['at least 75 percent attendance in each course', 'not in the text at all'])
  assert.deepEqual(parts.filter((p) => p.mark).map((p) => p.text), ['at least 75 percent attendance in each course'])
  assert.equal(parts.map((p) => p.text).join(''), P1)                                          // nothing is lost or changed
  const wrapped = highlightSegments('at least 75\npercent attendance', ['at least 75 percent attendance'])
  assert.deepEqual(wrapped, [{ text: 'at least 75\npercent attendance', mark: true }])
  assert.deepEqual(highlightSegments('abc', []), [{ text: 'abc', mark: false }])
  assert.deepEqual(highlightSegments('a.b (c)', ['a.b (c)']).filter((p) => p.mark).length, 1)   // punctuation in a quote is matched literally
})

test('evidenceByDocument keeps passages, claims and rejections together by passage', () => {
  const docs = evidenceByDocument({ passages, claims: evClaims, rejected: evRejected })
  assert.deepEqual(docs.map((d) => [d.filename, d.counts]), [['handbook.pdf', { passages: 2, claims: 1, rejected: 0 }], ['regulations.pdf', { passages: 1, claims: 0, rejected: 1 }]])
  assert.equal(docs[0].passages[0].claims[0].claim_id, 'C1')
  assert.equal(docs[1].passages[0].rejected[0].reason_code, 'quote_not_found')
  assert.equal(docs[0].passages[1].status, 'no_claims_confirmed')
  const legacy = evidenceByDocument({ passages: [{ chunk_id: 'a', document_id: 'd', filename: 'f' }, { chunk_id: 'b', document_id: 'd', filename: 'f' }], claims: [{ claim_id: 'C1', chunk_id: 'a', document_id: 'd' }] })
  assert.deepEqual(legacy[0].passages.map((p) => p.status), ['claims_confirmed', 'not_recorded'])    // older reports: derived, never invented
})

test('the report shows a comparison failure plainly and does not invent findings', async () => {
  const html = await inRouter('/src/components/investigations/ReportView.jsx', { report: view(report([], { stats: { comparison_failure: { code: 'invalid_model_response', reason: 'The language model did not return valid JSON.', attempts: 2 } }, counts: { claims: 2 } })) })
  assert.match(html, /Comparison not completed\./)
  assert.match(html, /The language model did not return valid JSON\. No finding was invented from it\./)
  assert.match(html, /No findings were proposed\./)
})

test('the report page has one heading level per section and a skip-friendly section menu', async () => {
  const html = await inRouter('/src/components/investigations/ReportView.jsx', { report: view(report([finding('scope_difference')], { passages, claims: evClaims, rejected_claims: evRejected })) })
  assert.equal((html.match(/<h1/g) ?? []).length, 0)
  assert.equal((html.match(/<h2/g) ?? []).length, 6)
  for (const id of ['overview', 'findings', 'evidence', 'graph', 'missing', 'rec']) assert.ok(html.includes(`<a href="#inv-${id}">`) && html.includes(`id="inv-${id}"`), id)
  assert.match(html, /<a href="#inv-history">History and follow-ups<\/a>/)
  assert.equal((html.match(/id="passage-k1"/g) ?? []).length, 1)
})

const panel = (props) => inRouter('/src/components/investigations/FollowUpPanel.jsx', { findings: [{ finding_id: 'F1', label: 'Scope difference' }], originalScopes: ['course_materials'], finding: null, onFinding() {}, onRun() {}, running: false, error: null, ...props })
const submit = (html) => html.match(/<button[^>]*type="submit"[^>]*>/)[0]

test('follow-up panel: states, original and added collections, missing-condition choices', async () => {
  const idle = await panel({})
  assert.match(idle, /The original report stays as it is/)
  assert.match(idle, /Choose a finding first/)
  assert.match(idle, /Write at least 10 characters, or choose a finding\./)
  assert.match(submit(idle), /disabled/)
  assert.match(idle, /In the original search/)
  assert.match(idle, /Adds this collection/)
  assert.match(idle, /F1 · Scope difference/)
  const about = await panel({ finding: { finding_id: 'F1', label: 'Scope difference' } })
  for (const label of ['Who it applies to', 'Exceptions or exemptions', 'Documentation required', 'Effective date or revision']) assert.ok(about.includes(label), label)
  assert.ok(!/Write at least 10/.test(about))
  assert.ok(!/disabled/.test(submit(about)))
  assert.match(await panel({ running: true, finding: { finding_id: 'F1', label: 'x' } }), /Searching…/)
  assert.match(await panel({ error: 'The model is busy.' }), /role="alert"[^>]*>.*The model is busy\./s)
  assert.match(await panel({ limitReached: true }), /reached its follow-up limit/)
})

test('graph: nodes added by a follow-up are marked, and every classification has a legend chip', async () => {
  const graph = { nodes: [{ id: 'D:d1', type: 'document', label: 'a.txt', scope: 'course_materials', origin: 'original' }, { id: 'D:d2', type: 'document', label: 'b.txt', scope: 'course_materials', origin: 'round-1' },
    { id: 'C1', type: 'claim', label: 'one', origin: 'original' }, { id: 'C2', type: 'claim', label: 'two', origin: 'round-1' },
    { id: 'F1', type: 'finding', kind: 'scope_difference', label: 'e', origin: 'round-1' }],
  edges: [{ source: 'D:d1', target: 'C1', relation: 'states' }, { source: 'D:d2', target: 'C2', relation: 'states' }, { source: 'F1', target: 'C1', relation: 'scope_difference' }, { source: 'F1', target: 'C2', relation: 'scope_difference' }] }
  const html = await inRouter('/src/components/investigations/EvidenceGraph.jsx', { report: view(report([finding('scope_difference')], { graph })) })
  assert.equal((html.match(/eg__node--new/g) ?? []).length, 3)
  assert.match(html, /added by a follow-up/)
  assert.match(html, /eg__edge--scope_difference/)
  assert.match(html, /Scope difference/)
})

test('normalizeRound keeps passages, rejected claims and the error', () => {
  const r = normalizeInvestigation({ investigation_id: ID, report: report([]), rounds: [{ round_no: 1, outcome: 'no_claims_confirmed', passages: [{ chunk_id: 'p', text: 't' }], rejected_claims: [{ claim: 'c', reason: 'r' }], error: { code: 'x', reason: 'y' } }] }).rounds[0]
  assert.deepEqual([r.passages.length, r.rejected.length, r.error.code], [1, 1, 'x'])
  const older = normalizeInvestigation({ investigation_id: ID, report: report([]), rounds: [{ round_no: 1, outcome: 'new_evidence' }] }).rounds[0]
  assert.deepEqual([older.rejected, older.error], [[], null])
})

test('saved list shows follow-up counts', async () => {
  const html = await inRouter('/src/components/investigations/SavedReports.jsx', { state: 'list', items: [{ id: ID, title: 'T', scopes: ['course_materials'], counts: { findings: 2 }, roundCount: 2, updatedAt: '2026-12-05T08:00:00Z' }], onDelete() {}, onRetry() {} })
  assert.match(html, /2 follow-ups/)
})

// ---------------------------------------------------------------- semantic validation display

test('an accepted claim shows its type, topic and how it was checked, without claiming proof', async () => {
  const quote = 'Every student must maintain at least 75 percent attendance in each course.'
  const report = normalizeReport({
    passages: [{ chunk_id: 'k1', document_id: 'd1', filename: 'policy-a.txt', knowledge_scope: 'course_materials', text: `Policy. ${quote}`, analysis_status: 'claims_confirmed' }],
    claims: [{ claim_id: 'C1', claim: 'Students must keep 75 percent attendance.', quote, chunk_id: 'k1', document_id: 'd1', filename: 'policy-a.txt', knowledge_scope: 'course_materials',
      claim_type: 'threshold', topic: 'attendance', support: { rules: 'passed', model: 'supported', model_reason: 'The sentence states it.', coverage: 0.8 } }],
    rejected_claims: [{ claim: 'Attendance is not required for laboratories.', proposed_quote: 'Laboratory courses follow the same policy.', reason: 'The claim says something is not required, but the quoted sentence contains no negation.',
      reason_code: 'unsupported_negative', stage: 'rule_check', chunk_id: 'k1', filename: 'policy-a.txt' },
      { claim: 'The rule is irrelevant.', proposed_quote: 'x', reason: 'A second check found it irrelevant.', reason_code: 'model_irrelevant', stage: 'model_check', model_reason: 'About the library.', chunk_id: 'k1', filename: 'policy-a.txt' }],
  })
  const html = await render('/src/components/investigations/SupportingEvidence.jsx', { passages: report.passages, claims: report.claims, rejected: report.rejected })
  assert.match(html, /Numeric requirement/)
  assert.match(html, />attendance</)
  assert.match(html, /compared with the quoted sentence by fixed rules, and a second model check agreed/)
  assert.match(html, /not proof that the sentence means what the claim says/)
  assert.match(html, /Rejected \(wording check\):/)
  assert.match(html, /Rejected \(second model check\):/)
  assert.match(html, /The model said: About the library\./)
  assert.ok(!/verified/i.test(html.replace(/unverified/gi, '')))
})

test('claims from older reports show no type or support line', async () => {
  const html = await render('/src/components/investigations/SupportingEvidence.jsx', { passages: [], claims: [{ claim_id: 'C1', claim: 'Old claim', quote: 'Old quote', document_id: 'd', filename: 'f.txt', knowledge_scope: 'course_materials' }], rejected: [] })
  assert.ok(!html.includes('inv-support') && !html.includes('inv-claimrow__kind'))
})

test('the report lists claims that were not compared, and corroborating claims on a finding', async () => {
  const report = normalizeReport({
    scopes: ['course_materials'], counts: {}, recommendations: [],
    claims: [], findings: [{ finding_id: 'F1', kind: 'genuine_potential_contradiction', label: 'Genuine potential contradiction', explanation: 'x', claim_ids: ['C1', 'C3'], corroborating_claim_ids: ['C2'], evidence: [] }],
    stats: { comparisons_skipped: [{ claim_ids: ['C1', 'C4'], reason_code: 'different_topics', reason: 'C1 is about attendance and C4 is about fees or payments, so they are not about the same rule.' }],
             claims_not_compared: [{ claim_id: 'C5', reason: 'C5 is an applicability statement, not a rule that can conflict with another.' }] },
  })
  const html = await render('/src/components/investigations/ReportView.jsx', { report })
  assert.match(html, /Not compared \(2\)/)
  assert.match(html, /C1 is about attendance and C4 is about fees or payments/)
  assert.match(html, /Also stated in the same documents by C2/)
})

test('the merged view keeps skipped comparisons from the server', async () => {
  const r = normalizeReport({ comparisons_skipped: [{ reason: 'a' }], claims_not_compared: [{ reason: 'b' }], stats: { comparisons_skipped: [{ reason: 'ignored' }] } })
  assert.deepEqual([r.skipped.length, r.notCompared.length, r.skipped[0].reason], [1, 1, 'a'])
})

test('a passage that was not read because it is unrelated is labelled as such and still shows its text', async () => {
  const report = normalizeReport({ passages: [{ chunk_id: 'k9', document_id: 'd9', filename: 'office.txt', knowledge_scope: 'research_documents', text: 'Office timings. The office opens at nine.', analysis_status: 'not_relevant' }], claims: [] })
  const html = await render('/src/components/investigations/SupportingEvidence.jsx', { passages: report.passages, claims: report.claims, rejected: report.rejected })
  assert.match(html, /Not read: the passage does not mention what the question asks about/)
  assert.match(html, /Office timings\. The office opens at nine\./)
})

test('a claim the rules confirmed but the second model check disagreed with says so plainly', async () => {
  const { supportText } = await load('/src/utils/investigation.js')
  const text = supportText({ support: { rules: 'passed', model: 'disagreed', model_reason: 'Different percentage.' } })
  assert.match(text, /fixed rules, which found it matches/)
  assert.match(text, /second model check disagreed, so read the quote yourself/)
  assert.ok(!/verified/i.test(text))
})
