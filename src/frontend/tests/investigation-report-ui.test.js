import assert from 'node:assert/strict'
import test, { after } from 'node:test'

import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'

import { normalizeReport } from '../src/api/investigations.js'
import { claimIndex, groupFindings, groupRecommendations, issueOf, leadSentences, summaryOf, tallyText, unknownsOf } from '../src/utils/investigation.js'
import { closeRenderer, load } from './render.js'

after(closeRenderer)

const matrix = (a, b, extra = []) => ({
  columns: [{ claim_id: 'C1', filename: 'policy-a.txt', page_number: null, knowledge_scope: 'course_materials', quote: `Students must keep ${a} attendance.` },
    { claim_id: 'C2', filename: 'rules-b.pdf', page_number: 4, knowledge_scope: 'academic_regulations', quote: `Students must keep ${b} attendance.` }],
  rows: [{ field: 'requirement', label: 'Requirement', cells: [{ text: a }, { text: b }], relation: 'different' }, ...extra],
})
const finding = (id, kind, extra = {}) => ({
  finding_id: id, kind, label: kind === 'scope_difference' ? 'Scope difference' : kind === 'apparent_agreement' ? 'Apparent agreement' : 'Genuine potential contradiction',
  summary: 's', explanation: 'The two documents state different attendance thresholds. Neither says who it applies to. A third sentence adds more detail.',
  claim_ids: ['C1', 'C2'], confidence: { level: 'medium', basis: ['Scope not stated.'] }, missing_context: [], matrix: matrix('75 percent', '80 percent'), evidence: [], signals: [], model_summary: '', ...extra,
})
const claims = [
  { claim_id: 'C1', claim: 'Students must keep 75 percent attendance.', quote: 'Students must keep 75 percent attendance.', topic: 'attendance', document_id: 'd1', filename: 'policy-a.txt', knowledge_scope: 'course_materials', chunk_id: 'k1', page_number: null },
  { claim_id: 'C2', claim: 'Students must keep 80 percent attendance.', quote: 'Students must keep 80 percent attendance.', topic: 'attendance', document_id: 'd2', filename: 'rules-b.pdf', knowledge_scope: 'academic_regulations', chunk_id: 'k2', page_number: 4 },
]
const make = (findings, extra = {}) => normalizeReport({ question: 'q', scopes: ['course_materials', 'academic_regulations'], outcome: 'analysed', mode: 'comprehensive', counts: { passages: 14, claims: 2, documents: 2, findings: findings.length },
  claims, findings, graph: { nodes: [], edges: [] }, missing_information: [], recommendations: [], ...extra })

async function view(report, props = {}) {
  const ReportView = (await load('/src/components/investigations/ReportView.jsx')).default
  return renderToStaticMarkup(createElement(MemoryRouter, null, createElement(ReportView, { report, ...props })))
}
const norm = (list) => list.map((f) => ({ ...f, claim_ids: f.claim_ids, corroborating_claim_ids: [], history: [], signals: [], missing_context: f.missing_context ?? [] }))

test('the issue of a finding is read from its own comparison table and claims: subject and each value with its document', () => {
  const issue = issueOf(norm([finding('F1', 'scope_difference')])[0], claimIndex(claims))
  assert.equal(issue.subject, 'Attendance requirement')
  assert.deepEqual(issue.values, [{ text: '75 percent', source: 'policy-a.txt' }, { text: '80 percent', source: 'rules-b.pdf' }])
  assert.equal(issue.same, false)
})

test('a finding without a comparison table shows no values at all: it never invents or lifts one out of a claim', () => {
  const issue = issueOf({ finding_id: 'F9', kind: 'possible_contradiction', claim_ids: ['C1', 'C2'], matrix: null }, claimIndex(claims))
  assert.equal(issue.subject, 'Attendance')
  assert.deepEqual(issue.values, [])
  assert.deepEqual(issueOf({ finding_id: 'F8', kind: 'insufficient_evidence', claim_ids: ['C404'], matrix: null }, new Map()).values, [])
})

test('lead sentences keep the first two and hand every remaining word to the opened finding', () => {
  const text = 'First sentence. Second one here. Third and last.'
  const { lead, rest } = leadSentences(text, 2)
  assert.equal(lead, 'First sentence. Second one here.')
  assert.equal(rest, 'Third and last.')
  assert.equal(`${lead} ${rest}`, text)
  assert.deepEqual(leadSentences('One only'), { lead: 'One only', rest: '' })
})

test('findings stating the same issue are grouped under one parent; none is dropped and nothing is reclassified', () => {
  const list = norm([finding('F1', 'scope_difference'), finding('F2', 'scope_difference', { confidence: { level: 'high', basis: [] } }), finding('F3', 'scope_difference'),
    finding('F4', 'genuine_potential_contradiction'), finding('F5', 'scope_difference', { matrix: matrix('75 percent', '65 percent') })])
  const groups = groupFindings(list, claimIndex(claims))
  assert.equal(groups.length, 3)                                                                // same kind and values: F1/F2/F3; a different kind (F4) and different values (F5) stay apart
  const same = groups.find((g) => g.count === 3)
  assert.equal(same.parent.finding_id, 'F2')                                                    // the most confident finding leads
  assert.deepEqual(same.related.map((f) => f.finding_id).sort(), ['F1', 'F3'])
  assert.deepEqual(groups.flatMap((g) => [g.parent, ...g.related]).map((f) => f.finding_id).sort(), ['F1', 'F2', 'F3', 'F4', 'F5'])
  assert.ok(groups.every((g) => [g.parent, ...g.related].every((f) => f.kind === g.parent.kind)))
})

test('findings with no readable values are never merged', () => {
  const bare = (id) => ({ finding_id: id, kind: 'insufficient_evidence', claim_ids: ['C1'], matrix: null })
  assert.equal(groupFindings([bare('F1'), bare('F2')], claimIndex(claims)).length, 2)
})

test('the summary counts only what the report holds and names the strongest issues', () => {
  const r = make(norm([finding('F1', 'scope_difference'), finding('F2', 'scope_difference'), finding('F3', 'apparent_agreement')]))
  const sum = summaryOf(r)
  assert.deepEqual([sum.status, sum.issues, sum.agreements, sum.claims, sum.passages], ['analysed', 2, 1, 2, 14])
  assert.equal(tallyText(sum.tally), '2 scope differences')
  assert.deepEqual(sum.headlines.map((h) => [h.subject, h.values, h.count]), [['Attendance requirement', ['75 percent', '80 percent'], 2]])
  assert.equal(summaryOf(make([], { stats: { comparison_failure: { reason: 'x' } } })).status, 'failed')
})

test('information not established lists each unknown once, with the findings it affects', () => {
  const missing = (field, label) => ({ field, label, detail: `${label} is not stated.` })
  const list = norm([finding('F1', 'scope_difference', { missing_context: [missing('population', 'Applicable student population'), missing('effective', 'Effective date')] }),
    finding('F2', 'scope_difference', { missing_context: [missing('population', 'Applicable student population')] })])
  const u = unknownsOf(list)
  assert.deepEqual(u.map((x) => [x.label, x.findings]), [['Applicable student population', ['F1', 'F2']], ['Effective date', ['F1']]])
})

test('identical recommendations are shown once with every finding they apply to', () => {
  assert.deepEqual(groupRecommendations([{ finding_id: 'F1', text: 'Ask who it applies to.' }, { finding_id: 'F2', text: 'Ask who it applies to.' }, { text: 'Check dates.' }]),
    [{ text: 'Ask who it applies to.', ids: ['F1', 'F2'] }, { text: 'Check dates.', ids: [] }])
})

test('report: the summary comes first, with status, mode, collections and counts, and cards show only the lead of the explanation', async () => {
  const html = await view(make(norm([finding('F1', 'scope_difference')])))
  assert.ok(html.indexOf('inv-status') < html.indexOf('inv-finding__title') && html.indexOf('inv-counts') < html.indexOf('inv-finding__title'))
  assert.match(html, /inv-status--analysed">Complete</)
  assert.match(html, /Comprehensive mode/)
  assert.match(html, /course materials, academic regulations/)
  for (const label of ['Passages analysed', 'Claims extracted', 'Key findings']) assert.ok(html.includes(label), label)
  assert.match(html, /<p class="inv-finding__summary">The two documents state different attendance thresholds\. Neither says who it applies to\.<\/p>/)
  assert.match(html, /<p class="inv-finding__rest">A third sentence adds more detail\.<\/p>/)           // the rest is kept, inside the opened finding
  assert.match(html, /<h3 class="inv-finding__title">Attendance requirement<\/h3>/)
  assert.match(html, /<span class="inv-issue__v">75 percent<\/span><small>policy-a\.txt<\/small>/)
})

test('report: the evidence of a finding is behind one View evidence control and is complete when opened', async () => {
  const html = await view(make(norm([finding('F1', 'scope_difference', { model_summary: 'Looks different.', missing_context: [{ field: 'effective', label: 'Effective date', detail: 'No date.' }] })])))
  const card = html.slice(html.indexOf('<article class="inv-finding'), html.indexOf('</article>'))
  assert.equal((card.match(/View evidence/g) ?? []).length, 1)
  assert.ok(card.indexOf('View evidence') < card.indexOf('inv-matrix'))                                 // everything below the control is the evidence
  for (const part of ['Compared claims', 'Students must keep 75 percent attendance.', 'rules-b.pdf, page 4', 'academic regulations', 'Exact quotation', 'Not established here', "Model&#x27;s wording (proposed, not checked):"]) assert.ok(card.includes(part), part)
  assert.ok(!/verified/i.test(html))
})

test('report: similar findings fold into one card with a related-comparisons control, and every one stays in the page', async () => {
  const html = await view(make(norm([finding('F1', 'scope_difference'), finding('F2', 'scope_difference'), finding('F3', 'scope_difference')])))
  assert.equal((html.match(/<article class="inv-finding inv-finding--scope_difference"/g) ?? []).length, 1)         // one parent card
  assert.match(html, /3 similar comparisons/)
  assert.match(html, /2 related comparisons of the same issue/)
  for (const id of ['F1', 'F2', 'F3']) assert.ok(html.includes(`aria-label="Scope difference ${id}"`), id)
})

test('report: different classifications keep their own treatment and are never merged', async () => {
  const html = await view(make(norm([finding('F1', 'scope_difference'), finding('F2', 'genuine_potential_contradiction'), finding('F3', 'insufficient_evidence', { matrix: null }), finding('F4', 'exception_relationship')])))
  for (const kind of ['scope_difference', 'genuine_potential_contradiction', 'insufficient_evidence', 'exception_relationship']) assert.ok(html.includes(`inv-kind inv-kind--${kind}`) && html.includes(`inv-finding--${kind}`), kind)
  assert.equal((html.match(/<article class="inv-finding /g) ?? []).length, 4)
})

test('report: agreements are folded away, but present', async () => {
  const html = await view(make(norm([finding('F1', 'scope_difference'), finding('F2', 'apparent_agreement')])))
  assert.match(html, /Apparent agreements \(1\)/)
  assert.match(html, /<details class="inv-agreements">/)
  assert.ok(html.includes('aria-label="Apparent agreement F2"'))
})

test('report: the Evidence Explorer is collapsed, lists documents first, and keeps every passage, claim and rejected proposal', async () => {
  const passages = [{ chunk_id: 'k1', document_id: 'd1', filename: 'policy-a.txt', knowledge_scope: 'course_materials', page_number: null, text: 'Intro. Students must keep 75 percent attendance. Outro.', analysis_status: 'claims_confirmed', rank: 1, score: 0.9 },
    { chunk_id: 'k2', document_id: 'd2', filename: 'rules-b.pdf', knowledge_scope: 'academic_regulations', page_number: 4, text: 'Students must keep 80 percent attendance.', analysis_status: 'claims_confirmed', rank: 2, score: 0.8 }]
  const html = await view(make(norm([finding('F1', 'scope_difference')]), { passages, rejected_claims: [{ claim: 'Invented', proposed_quote: 'Nothing like this.', reason: 'Not found.', stage: 'quote_check', chunk_id: 'k1' }] }))
  assert.match(html, /<h2 class="inv-h" id="inv-evidence-h">Evidence Explorer/)
  assert.match(html, /<details class="inv-explorer"><summary>/)                                         // closed by default (no open attribute)
  assert.equal((html.match(/<details class="inv-doc__fold"/g) ?? []).length, 2)
  assert.ok(html.indexOf('>policy-a.txt<') < html.indexOf('Passage 1'))                                  // document name before its passages
  for (const part of ['<mark>Students must keep 75 percent attendance.</mark>', 'Invented', 'Nothing like this.', 'Passage 1, page 4', '1 rejected']) assert.ok(html.includes(part), part)
})

test('report: information not established replaces the repeated per-finding label, and system limits are kept', async () => {
  const missing = [{ field: 'population', label: 'Applicable student population', detail: 'Neither passage says.' }]
  const html = await view(make(norm([finding('F1', 'scope_difference', { missing_context: missing }), finding('F2', 'scope_difference', { missing_context: missing, matrix: matrix('75 percent', '60 percent') })]),
    { missing_information: [{ source: 'system', text: 'Only the most relevant passages of each collection were analysed.' }] }))
  assert.ok(!html.includes('Not stated in the passages'))
  assert.equal((html.match(/<li><strong>Applicable student population<\/strong>/g) ?? []).length, 1)
  assert.match(html, /<small>F1, F2<\/small>/)
  assert.match(html, /Limits of this analysis \(1\)/)
  assert.match(html, /Only the most relevant passages of each collection were analysed\./)
})

test('report: follow-up links, citations and the empty state still work', async () => {
  const html = await view(make(norm([finding('F1', 'scope_difference')])), { onAsk() {} })
  assert.match(html, /Ask a follow-up about F1/)
  const empty = await view(make([], { outcome: 'no_evidence', counts: {} }))
  assert.match(empty, /No findings were proposed\. This does not show that none exist\./)
  assert.match(empty, /Nothing was flagged\./)
})

test('matrix: a general mention such as "A student" is shown and marked as general, not hidden or called not stated', async () => {
  const m = matrix('80 percent', '75 percent', [{ field: 'population', label: 'Applies to (students / cohort)', cells: [{ text: 'A student', generic: true }, { text: 'A student', generic: true }], relation: 'unknown' }])
  const html = await view(make(norm([finding('F1', 'genuine_potential_contradiction', { matrix: m })])))
  assert.match(html, /A student/)
  assert.match(html, /general mention only; no specific one is named/)
})
