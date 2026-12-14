import assert from 'node:assert/strict'
import test, { after } from 'node:test'

import { createClient } from '../src/api/client.js'
import { createInvestigationsApi, normalizeReport } from '../src/api/investigations.js'
import { MODE_TEXT, PASSAGE_STATUS_TEXT, retrievalText } from '../src/utils/investigation.js'
import { fakeFetch, fakeResponse } from './helpers.js'
import { closeRenderer, render } from './render.js'

after(closeRenderer)

const ID = '33333333-3333-4333-8333-333333333333'
const api = (fetchImpl) => createInvestigationsApi(createClient({ baseUrl: '/api', fetchImpl, getCsrfToken: () => 'csrf' }))
const RETRIEVAL = { passages_retrieved: 40, passages_selected: 15, passages_evaluated: 13, passages_skipped: 25, passages_failed: 2 }

test('API: a run sends the chosen mode, and nothing but the question, collections and mode', async () => {
  const fetchImpl = fakeFetch(() => fakeResponse(200, { investigation: { investigation_id: ID, report: { mode: 'comprehensive' } } }))
  await api(fetchImpl).run({ question: 'Do the attendance rules agree?', scopes: ['course_materials'], mode: 'comprehensive', claims: [{ quote: 'forged' }] })
  assert.deepEqual(JSON.parse(fetchImpl.calls[0].init.body), { question: 'Do the attendance rules agree?', scopes: ['course_materials'], mode: 'comprehensive' })
})

test('API: a run without a mode keeps the old request body', async () => {
  const fetchImpl = fakeFetch(() => fakeResponse(200, { investigation: { investigation_id: ID } }))
  await api(fetchImpl).run({ question: 'Do the attendance rules agree?', scopes: ['course_materials'] })
  assert.deepEqual(JSON.parse(fetchImpl.calls[0].init.body), { question: 'Do the attendance rules agree?', scopes: ['course_materials'] })
})

test('API: an unknown mode is never sent', async () => {
  const fetchImpl = fakeFetch(() => fakeResponse(200, { investigation: { investigation_id: ID } }))
  await api(fetchImpl).run({ question: 'Do the attendance rules agree?', scopes: ['course_materials'], mode: 'exhaustive' })
  assert.equal(JSON.parse(fetchImpl.calls[0].init.body).mode, undefined)
})

test('a report keeps its mode and retrieval counters, and an older report without them still loads as fast', () => {
  const report = normalizeReport({ mode: 'comprehensive', stats: { retrieval: RETRIEVAL } })
  assert.equal(report.mode, 'comprehensive')
  assert.equal(report.retrieval.passages_retrieved, 40)
  const old = normalizeReport({ question: 'q', stats: {} })
  assert.equal(old.mode, 'fast')
  assert.equal(old.retrieval, null)
})

test('retrieval text reports found, selected, analysed, not read and failed passages, and is empty without a record', () => {
  assert.equal(retrievalText(RETRIEVAL), '40 relevant passages found · 15 selected · 13 analysed · 25 not read · 2 could not be analysed')
  assert.equal(retrievalText({ passages_retrieved: 3, passages_selected: 3, passages_evaluated: 3 }), '3 relevant passages found · 3 selected · 3 analysed')
  assert.equal(retrievalText(null), '')
  assert.equal(retrievalText({}), '0 relevant passages found · 0 selected · 0 analysed')
})

test('the new passage statuses have plain-language text, and no text claims verification', () => {
  assert.match(PASSAGE_STATUS_TEXT.partly_analysed, /Partly analysed/)
  assert.match(PASSAGE_STATUS_TEXT.not_analysed_source_unavailable, /changed or was removed/)
  for (const text of [...Object.values(PASSAGE_STATUS_TEXT), ...Object.values(MODE_TEXT)]) assert.ok(!/verified/i.test(text), text)
})

const form = (props) => render('/src/pages/InvestigationsPage.jsx', { scopes: ['course_materials'], question: 'Do the attendance rules agree?', onScopes() {}, onQuestion() {}, onRun() {}, running: false, error: null, ...props }, 'InvestigationForm')

test('form: offers fast and comprehensive, with fast selected by default and the limit stated honestly', async () => {
  const html = await form({ mode: 'fast', onMode() {} })
  assert.match(html, /How much to read/)
  assert.match(html, /<strong>Fast<\/strong>/)
  assert.match(html, /<strong>Comprehensive<\/strong>/)
  assert.match(html, /up to the stated limits/)
  assert.equal((html.match(/name="inv-mode"[^>]*checked=""|checked=""[^>]*name="inv-mode"/g) ?? []).length, 1)
  assert.ok(!/Comprehensive<\/strong><small>[^<]*(every document|whole document)/i.test(html))
})

test('form: the mode choice is disabled while a run is in progress and absent when the page does not offer it', async () => {
  assert.match(await form({ mode: 'comprehensive', onMode() {}, running: true }), /<fieldset class="inv-form__mode" disabled/)
  assert.ok(!(await form({})).includes('inv-form__mode'))
})

test('report overview shows the mode and counters, and older reports show neither', async () => {
  const base = { question: 'q', scopes: ['course_materials'], outcome: 'partial', counts: { passages: 15, claims: 3, documents: 2, findings: 0 }, findings: [], claims: [], passages: [], missing_information: [], disclaimer: '' }
  const withRetrieval = await renderReport(normalizeReport({ ...base, mode: 'comprehensive', stats: { retrieval: RETRIEVAL } }))
  assert.match(withRetrieval, /Comprehensive mode: 40 relevant passages found · 15 selected · 13 analysed · 25 not read · 2 could not be analysed/)
  assert.ok(!(await renderReport(normalizeReport(base))).includes('inv-retrieval'))
})

async function renderReport(report) {
  const { MemoryRouter } = await import('react-router-dom')
  const { createElement } = await import('react')
  const { renderToStaticMarkup } = await import('react-dom/server')
  const { load } = await import('./render.js')
  const ReportView = (await load('/src/components/investigations/ReportView.jsx')).default
  return renderToStaticMarkup(createElement(MemoryRouter, null, createElement(ReportView, { report })))
}
