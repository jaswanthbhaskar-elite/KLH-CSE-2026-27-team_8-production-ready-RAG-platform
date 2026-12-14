import assert from 'node:assert/strict'
import test, { after } from 'node:test'

import { MemoryRouter } from 'react-router-dom'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

import { createClient } from '../src/api/client.js'
import { createInvestigationsApi, normalizeInvestigation, normalizeReport } from '../src/api/investigations.js'
import { navGroups } from '../src/utils/nav.js'
import { claimsByDocument, layoutGraph, neighbourhood, shorten, splitFindings } from '../src/utils/investigation.js'
import { fakeFetch, fakeResponse } from './helpers.js'
import { closeRenderer, load, render } from './render.js'

after(closeRenderer)

const evidence = (id, doc, file, quote, page = null) => ({ claim_id: id, document_id: doc, filename: file, knowledge_scope: 'course_materials', chunk_id: `k${id}`, page_number: page, quote, source_available: true })
const REPORT = {
  question: 'Do the attendance rules agree?', scopes: ['course_materials', 'academic_regulations'], outcome: 'analysed', model: 'llama3.2:3b',
  generated_at: '2026-12-03T08:00:00Z', disclaimer: 'Findings are leads proposed by a language model and are not established facts.',
  counts: { passages: 4, documents: 2, claims: 2, findings: 2 },
  claims: [
    { claim_id: 'C1', claim: 'Students need 75 percent', quote: 'at least 75 percent attendance', document_id: 'd1', filename: 'policy-a.txt', knowledge_scope: 'course_materials', chunk_id: 'k1', page_number: 2, source_available: true },
    { claim_id: 'C2', claim: 'Students need 65 percent', quote: 'at least 65 percent attendance', document_id: 'd2', filename: 'rules-b.txt', knowledge_scope: 'academic_regulations', chunk_id: 'k2', page_number: null, source_available: false },
  ],
  findings: [
    { finding_id: 'F2', kind: 'apparent_agreement', label: 'Apparent agreement', summary: 'Both mention attendance.', claim_ids: ['C1', 'C2'], evidence: [evidence('C1', 'd1', 'policy-a.txt', 'at least 75 percent attendance', 2)], signals: [], cross_document: true, cross_collection: true },
    { finding_id: 'F1', kind: 'possible_contradiction', label: 'Possible contradiction', summary: 'The thresholds seem to differ.', claim_ids: ['C1', 'C2'], evidence: [evidence('C1', 'd1', 'policy-a.txt', 'at least 75 percent attendance', 2), evidence('C2', 'd2', 'rules-b.txt', 'at least 65 percent attendance')], signals: [{ code: 'figures_differ', text: 'The quoted passages contain different figures: C1: 75; C2: 65.' }], cross_document: true, cross_collection: true },
  ],
  missing_information: [{ source: 'system', text: "No passages in collection 'research_documents' were relevant enough." }, { source: 'model_suggested', text: 'Which programme applies?' }],
  recommendations: [{ finding_id: 'F1', text: 'Read policy-a.txt and rules-b.txt side by side.' }, { finding_id: null, text: 'Treat every item in this report as a lead.' }],
  graph: {
    nodes: [{ id: 'D:d1', type: 'document', label: 'policy-a.txt', scope: 'course_materials' }, { id: 'D:d2', type: 'document', label: 'rules-b.txt', scope: 'academic_regulations' },
      { id: 'C1', type: 'claim', label: 'Students need 75 percent' }, { id: 'C2', type: 'claim', label: 'Students need 65 percent' },
      { id: 'F1', type: 'finding', kind: 'possible_contradiction', label: 'The thresholds seem to differ.' }, { id: 'F2', type: 'finding', kind: 'apparent_agreement', label: 'Both mention attendance.' }],
    edges: [{ source: 'D:d1', target: 'C1', relation: 'states' }, { source: 'D:d2', target: 'C2', relation: 'states' },
      { source: 'F1', target: 'C1', relation: 'possible_contradiction' }, { source: 'F1', target: 'C2', relation: 'possible_contradiction' },
      { source: 'F2', target: 'C1', relation: 'apparent_agreement' }, { source: 'F2', target: 'C2', relation: 'apparent_agreement' }],
  },
}
const ID = '22222222-2222-4222-8222-222222222222'

async function inRouter(path, name, props) {
  const mod = await load(path)
  return renderToStaticMarkup(createElement(MemoryRouter, null, createElement(mod[name] ?? mod.default, props)))
}

test('nav: Investigations appears for administrators only', () => {
  const ids = (role) => navGroups(role).flatMap((g) => g.items.map((i) => i.id))
  assert.ok(ids('admin').includes('investigate'))
  assert.ok(!ids('student').includes('investigate'))
  assert.ok(!ids('researcher').includes('investigate'))
})

test('API: paths, bodies and error handling; the browser sends only the question and collections', async () => {
  const fetchImpl = fakeFetch((url, init) => {
    if (url.endsWith('/investigations/run')) return fakeResponse(200, { investigation: { investigation_id: ID, title: 'T', saved: false, report: REPORT } })
    if (url.includes('/save')) return fakeResponse(200, { investigation: { investigation_id: ID, title: JSON.parse(init.body).title ?? 'T', saved: true } })
    if (init.method === 'DELETE') return fakeResponse(404, { status: 'refused', error_code: 'investigation_not_found', reason: 'No investigation of yours was found for that ID.', trace_id: 't' })
    if (url.includes('/investigations?')) return fakeResponse(200, { investigations: [{ investigation_id: ID, title: 'T', scopes: ['course_materials'], counts: { findings: 1 } }], total: 1 })
    return fakeResponse(403, { status: 'refused', error_code: 'not_admin', reason: "Role 'student' is not permitted to do this.", trace_id: 't' })
  })
  const api = createInvestigationsApi(createClient({ baseUrl: '/api', fetchImpl, getCsrfToken: () => 'csrf' }))
  const run = await api.run({ question: 'Do the rules agree?', scopes: ['course_materials', 'academic_regulations'] })
  assert.deepEqual(JSON.parse(fetchImpl.calls[0].init.body), { question: 'Do the rules agree?', scopes: ['course_materials', 'academic_regulations'] })
  assert.equal(run.report.findings.length, 2)
  assert.equal((await api.save({ id: ID, title: 'Mine' })).saved, true)
  assert.equal((await api.list({ q: ' att ' })).items.length, 1)
  assert.match(fetchImpl.calls[2].url, /q=att/)
  await assert.rejects(api.remove({ id: ID }), (e) => e.status === 404 && e.code === 'investigation_not_found')
  await assert.rejects(api.get({ id: ID }), (e) => e.status === 403 && e.code === 'not_admin')
  for (const call of fetchImpl.calls.filter((c) => c.init.method !== 'GET')) assert.ok(JSON.stringify(call.init.headers).toLowerCase().includes('csrf'))
})

test('normalizers add nothing that the server did not send', () => {
  const r = normalizeReport({})
  assert.deepEqual([r.claims, r.findings, r.missing, r.recommendations, r.graph.nodes], [[], [], [], [], []])
  assert.equal(normalizeInvestigation({}).report, null)
})

test('splitFindings puts issues first in a fixed order and agreements apart', () => {
  const { issues, agreements } = splitFindings(REPORT.findings)
  assert.deepEqual(issues.map((f) => f.finding_id), ['F1'])
  assert.deepEqual(agreements.map((f) => f.finding_id), ['F2'])
  assert.deepEqual(claimsByDocument(REPORT.claims).map((g) => g.filename), ['policy-a.txt', 'rules-b.txt'])
})

test('layout puts documents, claims and findings in three columns inside the canvas', () => {
  const { positions, width, height } = layoutGraph(REPORT.graph)
  assert.ok(positions['D:d1'].x < positions.C1.x && positions.C1.x < positions.F1.x)
  for (const p of Object.values(positions)) assert.ok(p.x > 0 && p.x < width && p.y > 0 && p.y < height)
  assert.equal(new Set(Object.values(positions).map((p) => `${p.x},${p.y}`)).size, 6)
  assert.deepEqual(layoutGraph({ nodes: [], edges: [] }).positions, {})
})

test('selecting a node lights its neighbours only', () => {
  const finding = neighbourhood(REPORT.graph, 'F1')
  assert.deepEqual([...finding.ids].sort(), ['C1', 'C2', 'D:d1', 'D:d2', 'F1'])
  assert.ok(!finding.ids.has('F2'))
  const doc = neighbourhood(REPORT.graph, 'D:d1')
  assert.deepEqual([...doc.ids].sort(), ['C1', 'D:d1'])
  assert.equal(shorten('x'.repeat(100), 10).length, 10)
})

test('report view: every section, labelled as unverified, with cited quotes', async () => {
  const html = await inRouter('/src/components/investigations/ReportView.jsx', 'default', { report: normalizeReport(REPORT) })
  const order = ['overview', 'findings', 'evidence', 'graph', 'missing', 'rec'].map((id) => {
    const at = html.indexOf(`id="inv-${id}-h"`)
    assert.ok(at > 0, id)
    return at
  })
  assert.deepEqual(order, [...order].sort((a, b) => a - b))                                    // the sections come in this order
  assert.match(html, /aria-label="Report sections"/)
  assert.equal((html.match(/needs human review|Unverified/gi) ?? []).length, 0)                // one note in the overview, not one per finding
  assert.match(html, /class="inv-note">Findings are leads proposed by a language model/)
  assert.equal((html.match(/inv-note/g) ?? []).length, 1)
  assert.match(html, /Possible contradiction/)
  assert.match(html, /at least 65 percent attendance/)
  assert.match(html, /policy-a\.txt, page 2/)
  assert.match(html, /different figures/)
  assert.match(html, /Suggested by the model; not checked/)
  assert.match(html, /source document has since been deleted; the quote was kept/)
  assert.ok(!/verified fact|confirmed contradiction|proven/i.test(html.replace(/Unverified/g, '')))
})

test('report view: empty report says so honestly and draws nothing', async () => {
  const html = await inRouter('/src/components/investigations/ReportView.jsx', 'default', { report: normalizeReport({ outcome: 'no_evidence', missing_information: [{ source: 'system', text: 'No relevant passages were found, so there is nothing to analyse.' }] }) })
  assert.match(html, /No findings were proposed\. This does not show that none exist\./)
  assert.match(html, /No passages were retrieved, so there is no evidence to show\./)
  assert.match(html, /nothing to draw/)
  assert.match(html, /No evidence could be confirmed/)
})

test('graph: nodes are keyboard-operable buttons; a selection shows its cited text and dims the rest', async () => {
  const html = await inRouter('/src/components/investigations/EvidenceGraph.jsx', 'default', { report: normalizeReport(REPORT), initialSelected: 'F1' })
  assert.equal((html.match(/role="button"/g) ?? []).length, 6)
  assert.match(html, /tabindex="0"/)
  assert.match(html, /aria-pressed="true"/)
  assert.match(html, /Proposed by the model\. Not established\. Needs human review\./)
  assert.match(html, /eg__node--dim/)
  assert.match(html, /Show findings/)
  const idle = await inRouter('/src/components/investigations/EvidenceGraph.jsx', 'default', { report: normalizeReport(REPORT) })
  assert.match(idle, /Select a document, claim or finding/)
  assert.ok(!idle.includes('eg__node--dim'))
})

test('form: shows what is missing and disables running until valid', async () => {
  const form = (props) => render('/src/pages/InvestigationsPage.jsx', { scopes: [], question: '', onScopes() {}, onQuestion() {}, onRun() {}, running: false, error: null, ...props }, 'InvestigationForm')
  const empty = await form({})
  assert.match(empty, /Choose at least one collection\./)
  const button = (html) => html.match(/<button[^>]*type="submit"[^>]*>/)[0]
  assert.match(button(empty), /disabled/)
  assert.match(await form({ scopes: ['course_materials'], question: 'short' }), /Write at least 10 characters\./)
  const ready = await form({ scopes: ['course_materials', 'academic_regulations'], question: 'Do the attendance rules agree?' })
  assert.ok(!/Choose at least|Write at least/.test(ready))
  assert.ok(!/disabled/.test(button(ready)))
  assert.equal((ready.match(/checked=""/g) ?? []).length, 2)
  assert.match(await form({ running: true, scopes: ['course_materials'], question: 'Do the attendance rules agree?' }), /Investigating…/)
  assert.match(await form({ error: 'Ollama is not reachable.' }), /role="alert"[^>]*>.*Ollama is not reachable\./s)
})

test('saved reports list: loading, error, empty and list states, with delete controls', async () => {
  const view = (props) => inRouter('/src/components/investigations/SavedReports.jsx', 'default', { items: [], onDelete() {}, onRetry() {}, ...props })
  assert.match(await view({ state: 'loading' }), /Loading saved investigations/)
  const err = await view({ state: 'error', error: 'Could not reach the server.' })
  assert.match(err, /role="alert"/)
  assert.match(err, /Try again/)
  assert.match(await view({ state: 'empty' }), /No saved reports yet/)
  const list = await view({ state: 'list', activeId: ID, items: [{ id: ID, title: 'Attendance check', scopes: ['course_materials'], counts: { findings: 1 }, updatedAt: '2026-12-03T08:00:00Z' }] })
  assert.match(list, new RegExp(`href="/investigations/${ID}"`))
  assert.match(list, /Delete report: Attendance check/)
  assert.match(list, /1 finding/)
  assert.match(list, /aria-current="page"/)
})
