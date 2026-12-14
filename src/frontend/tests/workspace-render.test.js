// Renders the real components (compiled in memory by the project's own Vite) to HTML and checks what a person would see.
import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'

import { closeRenderer, load } from './render.js'

after(closeRenderer)

const ERR = { message: 'The server could not be reached.' }
const SAVED = {
  traceId: 't1', question: 'What is the minimum attendance?', purpose: 'academic', answer: 'It is 75 percent.', model: 'llama3.2:3b',
  answeredAt: '2026-11-30T03:00:00Z', savedAt: '2026-11-30T03:05:00Z',
  citations: [{ key: 'c1', documentId: 'd1', filename: 'policy.txt', chunkId: 'c1', pageNumber: 2, score: 0.8, excerpt: 'Every student must keep 75 percent.' }],
}

async function html(path, name, props, router = false) {
  const mod = await load(path)
  const el = createElement(mod[name], props)
  return renderToStaticMarkup(router ? createElement(MemoryRouter, null, el) : el)
}

const savedProps = (over) => ({ status: 'ready', items: [SAVED], visible: [SAVED], error: null, query: '', onQuery() {}, onRetry() {}, conversations: [], onCopy() {}, onRemove() {}, ...over })

// ------------------------------------------------------------- saved answers

test('saved answers: loading shows skeletons, not an empty message', async () => {
  const out = await html('/src/pages/SavedPage.jsx', 'SavedBody', savedProps({ status: 'loading', items: [], visible: [] }), true)
  assert.match(out, /Loading saved answers/)
  assert.doesNotMatch(out, /Nothing saved yet/)
})

test('saved answers: error offers a retry and shows the message', async () => {
  const out = await html('/src/pages/SavedPage.jsx', 'SavedBody', savedProps({ status: 'error', items: [], visible: [], error: ERR }), true)
  assert.match(out, /role="alert"/)
  assert.match(out, /could not be reached/)
  assert.match(out, /Try again/)
})

test('saved answers: empty state invites a first question', async () => {
  const out = await html('/src/pages/SavedPage.jsx', 'SavedBody', savedProps({ items: [], visible: [] }), true)
  assert.match(out, /Nothing saved yet/)
  assert.match(out, /href="\/chat"/)
})

test('saved answers: a search with no hits says so', async () => {
  const out = await html('/src/pages/SavedPage.jsx', 'SavedBody', savedProps({ visible: [], query: 'zebra' }), true)
  assert.match(out, /No matches/)
  assert.match(out, /zebra/)
})

test('saved answers: a card shows question, answer, date and the source count, with remove and copy', async () => {
  const out = await html('/src/pages/SavedPage.jsx', 'SavedBody', savedProps(), true)
  assert.match(out, /What is the minimum attendance\?/)
  assert.match(out, /It is 75 percent\./)
  assert.match(out, /1 cited source/)
  assert.match(out, /Copy answer/)
  assert.match(out, /Remove/)
  assert.match(out, /no longer open/)           // no live conversation in this tab: the saved copy stands alone
})

test('saved answers: links back to the conversation while it still exists in this tab', async () => {
  const conv = { id: 'conv-9', messages: [{ response: { traceId: 't1' } }] }
  const out = await html('/src/pages/SavedPage.jsx', 'SavedBody', savedProps({ conversations: [conv] }), true)
  assert.match(out, /href="\/c\/conv-9"/)
  assert.match(out, /Open conversation/)
})

// ------------------------------------------------------------- answer actions and feedback

const actions = (state) => html('/src/components/chat/AnswerActions.jsx', 'default', { answer: 'It is 75 percent.', state, onToggleSave() {}, onRate() {} })

test('answer actions: fresh answer offers copy, save and both ratings, none pressed', async () => {
  const out = await actions({ saved: false, rating: null, comment: null, busy: false })
  assert.match(out, /Copy answer/)
  assert.match(out, /aria-label="Helpful"[^>]*|aria-pressed="false"/)
  assert.equal((out.match(/aria-pressed="false"/g) || []).length, 3)
  assert.doesNotMatch(out, /Saved</)
})

test('answer actions: saved and rated states are announced', async () => {
  const out = await actions({ saved: true, rating: 'up', comment: null, busy: false })
  assert.match(out, /Saved/)
  assert.match(out, /act--up/)
  assert.match(out, /Helpful<\/span>/)
  assert.match(out, /Add a note/)
})

test('answer actions: controls are disabled while a change is in flight', async () => {
  const out = await actions({ saved: false, rating: null, comment: null, busy: true })
  assert.equal((out.match(/disabled=""/g) || []).length, 3)      // save and both ratings; copying stays available
})

test('feedback form: optional note, limit and who can read it', async () => {
  const out = await html('/src/components/chat/AnswerActions.jsx', 'FeedbackForm', { initial: 'old', busy: false, onSubmit() {}, onCancel() {} })
  assert.match(out, /Optional/)
  assert.match(out, /maxLength="500"/)
  assert.match(out, /Administrators can read this note/)
  assert.match(out, />old</)
})

// ------------------------------------------------------------- dashboard

const queries = {
  status: 'ready',
  data: {
    collection_started_at: '2026-11-30T03:00:00Z', total_queries: 6, answered: 3, refused: 2, needs_review: 1,
    not_answered_by_reason: [{ reason: 'insufficient_context', count: 1 }, { reason: 'access_denied', count: 1 }],
    daily: [
      { date: '2026-11-29', total: null, answered: null, refused: null, needs_review: null },
      { date: '2026-11-30', total: 6, answered: 3, refused: 2, needs_review: 1 },
    ],
  },
}
const knowledge = { status: 'ready', data: { total_documents: 2, documents_by_scope: [{ scope: 'course_materials', documents: 2 }], indexed_chunks: { available: true, value: 14 }, ingestion_status: { available: true, counts: [{ status: 'ready', documents: 2 }] }, recent_documents: [{ document_id: 'd1', filename: 'policy.txt', scope: 'course_materials', uploaded_at: '2026-11-30T03:00:00Z', chunks: 7 }] } }
const feedbackEmpty = { status: 'ready', data: { positive: 0, negative: 0, total: 0, positive_ratio: { available: false, reason: 'No feedback has been given yet.' }, recent: [], recent_note: 'No user is identified.' } }
const usage = { status: 'ready', data: { top_scopes: [{ scope: 'course_materials', queries: 4 }, { scope: '(all authorized scopes)', queries: 1 }], top_documents: [{ document_id: 'd1', filename: 'policy.txt', scope: 'course_materials', times_cited: 3 }], recent_activity: [{ at: '2026-11-30T03:00:00Z', status: 'refused', reason: 'insufficient_context', purpose: 'academic', role: 'student', scopes: ['course_materials'] }], top_scopes_note: 'n1', top_documents_note: 'n2' } }
const body = (sections) => html('/src/pages/AnalyticsPage.jsx', 'AnalyticsBody', { sections, reload() {} })

test('dashboard: every section shows loading skeletons first', async () => {
  const loading = { status: 'loading', data: null, error: null }
  const out = await body({ knowledge: loading, queries: loading, feedback: loading, usage: loading })
  assert.equal((out.match(/role="status" aria-label="Loading/g) || []).length, 4)
  assert.match(out, /aria-busy="true"/)
})

test('dashboard: a failing section shows its own error and the others still render', async () => {
  const out = await body({ knowledge, queries: { status: 'error', data: null, error: { message: 'Role is not permitted.' } }, feedback: feedbackEmpty, usage })
  assert.match(out, /Role is not permitted\./)
  assert.match(out, /Try again/)
  assert.match(out, /policy\.txt/)               // knowledge still rendered
  assert.match(out, /Platform analytics/)
})

test('dashboard: real figures, collection date, and honest handling of missing days and missing feedback', async () => {
  const out = await body({ knowledge, queries, feedback: feedbackEmpty, usage })
  assert.match(out, /Total queries/)
  assert.match(out, />6</)
  assert.match(out, /Not enough information/)
  assert.match(out, /Access denied by role rules/)
  assert.match(out, /from \w+ \d+, 2026|from \d+ \w+ 2026|from 30 Nov 2026|from Nov 30, 2026/)      // collection start is stated
  assert.match(out, /(Nov 29|29 Nov): not collected/)                       // an uncollected day is never drawn as zero
  assert.match(out, /Not collected/)
  assert.match(out, /Unavailable/)                                  // no feedback yet: the share is unavailable, not 0%
  assert.match(out, /No feedback has been given yet\./)
  assert.doesNotMatch(out, />0%</)
})

test('dashboard: empty database shows real zeros for counts and empty-state messages for lists', async () => {
  const empty = {
    knowledge: { status: 'ready', data: { total_documents: 0, documents_by_scope: [], indexed_chunks: { available: true, value: 0 }, ingestion_status: { available: true, counts: [] }, recent_documents: [] } },
    queries: { status: 'ready', data: { collection_started_at: '2026-11-30T03:00:00Z', total_queries: 0, answered: 0, refused: 0, needs_review: 0, not_answered_by_reason: [], daily: [{ date: '2026-11-30', total: 0, answered: 0, refused: 0, needs_review: 0 }] } },
    feedback: feedbackEmpty,
    usage: { status: 'ready', data: { top_scopes: [], top_documents: [], recent_activity: [], top_scopes_note: '', top_documents_note: '' } },
  }
  const out = await body(empty)
  assert.match(out, /No documents have been uploaded\./)
  assert.match(out, /No queries have been recorded yet\./)
  assert.match(out, /Every recorded question was answered\./)
  assert.match(out, /No answer has cited a document yet\./)
  assert.match(out, /No activity yet\./)
})

test('dashboard: usage shows scopes, cited documents and recent activity without any user identity', async () => {
  const out = await body({ knowledge, queries, feedback: feedbackEmpty, usage })
  assert.match(out, /Course materials/)
  assert.match(out, /\(all authorized scopes\)/)
  assert.match(out, /policy\.txt/)
  assert.doesNotMatch(out, /user_id|@klh|email/i)
})

test('dashboard: feedback with data shows counts, share and the recent note, no identity', async () => {
  const fb = { status: 'ready', data: { positive: 2, negative: 1, total: 3, positive_ratio: { available: true, value: 0.6667 }, recent: [{ rating: 'down', comment: 'Missed the exception', updated_at: '2026-11-30T03:00:00Z' }], recent_note: 'No user is identified.' } }
  const out = await body({ knowledge, queries, feedback: fb, usage })
  assert.match(out, /67%/)
  assert.match(out, /Missed the exception/)
  assert.match(out, /Not helpful/)
})

// ------------------------------------------------------------- redesign screens
const DOC = { document_id: 'd1', filename: 'Exam rules.pdf', knowledge_scope: 'academic_regulations', file_type: 'pdf', chunk_count: 12, page_count: 4, file_size_bytes: 20480, uploaded_at: '2026-11-20T00:00:00Z', uploaded_by: 'admin', status: 'indexed' }
const COLLECTIONS = [{ id: 'academic_regulations', label: 'Academic regulations', hint: 'Rules' }, { id: 'course_materials', label: 'Course materials', hint: 'Notes' }]
const libProps = (over) => ({
  role: 'admin', admin: true, collections: COLLECTIONS, status: 'ready', documents: [DOC], visible: [DOC], error: null, counts: { academic_regulations: 1, course_materials: 0 },
  query: '', onQuery() {}, scope: 'all', onScope() {}, kind: 'all', onKind() {}, sort: 'newest', onSort() {}, onRetry() {}, onAskCollection() {}, onOpenDocument() {},
  visibleCollections: [], ...over,
})

test('library (admin): documents show type, collection, metadata and a manage link', async () => {
  const out = await html('/src/components/library/LibraryBody.jsx', 'default', libProps(), true)
  assert.match(out, /Exam rules\.pdf/)
  assert.match(out, /Academic regulations/)
  assert.match(out, /12 passages/)
  assert.match(out, /href="\/documents"/)
})

test('library (admin): loading, error, empty and no-match states', async () => {
  const path = '/src/components/library/LibraryBody.jsx'
  assert.match(await html(path, 'default', libProps({ status: 'loading', documents: [], visible: [] }), true), /Loading documents/)
  const err = await html(path, 'default', libProps({ status: 'error', documents: [], visible: [], error: ERR }), true)
  assert.match(err, /role="alert"/); assert.match(err, /Try again/)
  assert.match(await html(path, 'default', libProps({ documents: [], visible: [] }), true), /No documents yet/)
  assert.match(await html(path, 'default', libProps({ visible: [] }), true), /No matching documents/)
})

test('library (student): no document list, no manage link; unavailable collections are marked', async () => {
  const out = await html('/src/components/library/LibraryBody.jsx', 'default', libProps({
    role: 'student', admin: false, documents: [], visible: [], counts: null,
    visibleCollections: [...COLLECTIONS, { id: 'administrative_documents', label: 'Administrative documents', hint: 'Internal' }],
  }), true)
  assert.doesNotMatch(out, /href="\/documents"/)
  assert.doesNotMatch(out, /Exam rules/)
  assert.match(out, /Available to you/)
  assert.match(out, /Not available/)
  assert.match(out, /Not part of the Student role/)
})

test('home: dashboard shows the greeting, quick actions, collections, activity and only the stats it was given', async () => {
  const out = await html('/src/components/home/HomeBody.jsx', 'default', {
    greeting: 'Good morning', name: 'Asha', summary: 'Student access to 2 collections.', askSlot: createElement('div', { id: 'ask-slot' }), savedCount: 3,
    collections: COLLECTIONS, counts: null, onAskCollection() {}, tiles: [{ label: 'Saved answers', value: 3, hint: 'Kept in your account' }],
    activity: [{ kind: 'chat', id: 'c1', title: 'Fees question', at: '2026-11-30T00:00:00Z', to: '/c/c1' }], activityStatus: 'ready',
  }, true)
  assert.match(out, /Good morning, Asha/)
  assert.match(out, /id="ask-slot"/)
  assert.match(out, /href="\/chat"/); assert.match(out, /href="\/library"/); assert.match(out, /href="\/saved"/)
  assert.match(out, /3 kept for later/)
  assert.match(out, /Academic regulations/)
  assert.doesNotMatch(out, /documents<\/span>/) // no document counts for non-admins
  assert.match(out, /Fees question/); assert.match(out, /href="\/c\/c1"/)
  assert.doesNotMatch(out, /Platform questions/)
})

test('home: empty activity explains itself; loading shows skeletons; admin counts are shown when known', async () => {
  const base = { greeting: 'Welcome', name: '', summary: 's', askSlot: null, savedCount: null, collections: COLLECTIONS, onAskCollection() {}, tiles: [], activity: [] }
  const empty = await html('/src/components/home/HomeBody.jsx', 'default', { ...base, counts: null, activityStatus: 'ready' }, true)
  assert.match(empty, /Nothing yet/)
  const loading = await html('/src/components/home/HomeBody.jsx', 'default', { ...base, counts: null, activityStatus: 'loading' }, true)
  assert.match(loading, /Loading recent activity/)
  const admin = await html('/src/components/home/HomeBody.jsx', 'default', { ...base, counts: { academic_regulations: 1, course_materials: 0 }, activityStatus: 'ready' }, true)
  assert.match(admin, /<strong>1<\/strong><span>document<\/span>/); assert.match(admin, /<strong>0<\/strong><span>documents<\/span>/)
})

test('chat: citations render as numbered chips with file, page and a passage preview', async () => {
  const sources = [
    { key: 'k1', filename: 'policy.txt', pageNumber: 2, score: 0.8, excerpt: 'Every student must keep 75 percent attendance.' },
    { key: 'k2', filename: 'rules.pdf', pageNumber: null, score: 0.5, excerpt: '' },
  ]
  const out = await html('/src/components/chat/SourceList.jsx', 'default', { sources, onOpen() {}, activeKey: 'k1', panelOpen: true, label: 'cited source' })
  assert.match(out, /2 cited sources/)
  assert.match(out, /Source 1: policy\.txt, p\. 2/)
  assert.match(out, /Source 2: rules\.pdf"/)
  assert.match(out, /75 percent attendance/)
  assert.match(out, /cite--active/)
})

test('sidebar nav data drives which links render for each role', async () => {
  const mod = await load('/src/utils/nav.js')
  assert.equal(mod.navGroups('student').some((g) => g.id === 'admin'), false)
  assert.equal(mod.navGroups('admin').some((g) => g.id === 'admin'), true)
})

// ------------------------------------------------------------- theme switch and home layout

test('home: statistics never show trends or percentage changes', async () => {
  const out = await html('/src/components/home/HomeBody.jsx', 'default', {
    greeting: 'Hello', name: 'A', summary: 's', askSlot: null, savedCount: 2, collections: COLLECTIONS, counts: null, onAskCollection() {},
    tiles: [{ label: 'Saved answers', value: 2, hint: 'Kept in your account' }], activity: [], activityStatus: 'ready',
  }, true)
  assert.doesNotMatch(out, /%|↑|↓|▲|▼|vs\.? last|since last|trend/i)
  assert.match(out, /Your usage/)
})

test('home: the activity rail is sticky only on tall, wide viewports', async () => {
  const { readFileSync } = await import('node:fs')
  const css = readFileSync(new URL('../src/styles/home.css', import.meta.url), 'utf8')
  const base = css.replace(/@media[^{]*\{[\s\S]*?\}\s*\}/g, '')
  assert.doesNotMatch(base.match(/\.home__rail\s*\{[^}]*\}/)?.[0] ?? '', /sticky/)
  assert.match(css, /@media \(min-width: 1100px\) and \(min-height: 900px\)\s*\{\s*\.home__rail\s*\{[^}]*position: sticky/)
})

// ------------------------------------------------------------- dark-only identity

test('theme: the app is dark only, with no switch, no light palette and self-hosted fonts', async () => {
  const { readFileSync, existsSync } = await import('node:fs')
  const read = (p) => readFileSync(new URL(p, import.meta.url), 'utf8')
  const tokens = read('../src/styles/tokens.css')
  assert.doesNotMatch(tokens, /data-theme=.light./)
  assert.match(tokens, /color-scheme: dark/)
  assert.doesNotMatch(read('../index.html'), /localStorage|data-theme/)
  assert.doesNotMatch(read('../src/components/layout/Sidebar.jsx'), /Theme/)
  for (const f of ['bricolage-grotesque', 'instrument-sans', 'jetbrains-mono-400', 'jetbrains-mono-500']) {
    assert.ok(existsSync(new URL(`../public/fonts/${f}.woff2`, import.meta.url)), `${f}.woff2 is bundled`)
    assert.match(tokens, new RegExp(`/fonts/${f}\\.woff2`))
  }
  assert.doesNotMatch(tokens, /https?:\/\/(fonts\.googleapis|fonts\.gstatic)/)
})

test('home: each collection ledger row shows its real collection id and a hue', async () => {
  const out = await html('/src/components/home/HomeBody.jsx', 'default', {
    greeting: 'Hi', name: '', summary: 's', askSlot: null, savedCount: null, collections: COLLECTIONS, counts: null, onAskCollection() {}, tiles: [], activity: [], activityStatus: 'ready',
  }, true)
  for (const c of COLLECTIONS) assert.match(out, new RegExp(`class="ledger__id">${c.id}<`))
})

// ------------------------------------------------------------- structural redesign

test('home: collections are a ledger and activity is a day-grouped timeline (no card grid)', async () => {
  const out = await html('/src/components/home/HomeBody.jsx', 'default', {
    greeting: 'Hi', name: 'A', summary: 's', askSlot: null, savedCount: 1, collections: COLLECTIONS, counts: null, onAskCollection() {}, tiles: [],
    activity: [{ kind: 'chat', id: 'c1', title: 'Exam rules', at: new Date().toISOString(), to: '/c/c1' }, { kind: 'saved', id: 't1', title: 'Fees', at: '2020-01-01T00:00:00Z', to: '/saved' }], activityStatus: 'ready',
  }, true)
  assert.match(out, /class="ledger"/)
  assert.match(out, /class="timeline"/)
  assert.doesNotMatch(out, /class="collections"|home__rail|class="collection"/)
  assert.match(out, />Today</)
  assert.match(out, /href="\/c\/c1"/)
  assert.match(out, /What do you need to find out\?/)
  assert.doesNotMatch(out, /class="figures"/)       // no stats were given, so no usage band is drawn
})

test('chat: a question renders as a numbered heading with its collections, and sources form an evidence trail', async () => {
  const msg = { id: 'u1', role: 'user', content: 'What is the attendance rule?', purpose: 'academic', scopes: ['academic_regulations'] }
  const q = await html('/src/components/chat/Message.jsx', 'default', { message: msg, turn: 2 })
  assert.match(q, /class="turn__no"[^>]*>Q2</)
  assert.match(q, /<h3 class="turn__question">What is the attendance rule\?/)
  assert.match(q, /Academic regulations/)
  const sources = [{ key: 'k1', filename: 'policy.txt', pageNumber: 2, score: 0.8, excerpt: 'Keep 75 percent.' }]
  const answer = { id: 'a1', role: 'assistant', state: 'done', response: { status: 'answered', answer: 'It is 75 percent.', citations: sources, traceId: 'trace-123', model: 'm', httpStatus: 200 } }
  const a = await html('/src/components/chat/Message.jsx', 'default', { message: answer, onOpenSources() {}, onRetry() {}, onStop() {}, activeKey: null, panelOpen: false })
  assert.match(a, /turn__a-grid--evidence/)
  assert.match(a, /class="evidence"/)
  assert.match(a, /class="evidence__trail"/)
  assert.match(a, /aria-label="Open source 1: policy\.txt"/)      // the cite strip inside the answer links to the same passage
  assert.match(a, /Cites/)
})

test('chat: with no sources the answer has no evidence column', async () => {
  const answer = { id: 'a2', role: 'assistant', state: 'done', response: { status: 'refused', errorCode: 'insufficient_context', reason: 'Not enough information.', citations: [], traceId: 'trace-1', httpStatus: 200 } }
  const out = await html('/src/components/chat/Message.jsx', 'default', { message: answer, onOpenSources() {}, onRetry() {}, onStop() {}, activeKey: null, panelOpen: false })
  assert.doesNotMatch(out, /class="evidence"/)
  assert.doesNotMatch(out, /turn__a-grid--evidence/)
})

test('library: the collection index shows real counts and shares for admins, and none for students', async () => {
  const admin = await html('/src/components/library/LibraryBody.jsx', 'default', libProps(), true)
  assert.match(admin, /class="stacks"/)
  assert.match(admin, /class="stack__n">1</)
  assert.match(admin, /class="dlist"/)
  assert.match(admin, /dlist__row/)
  const student = await html('/src/components/library/LibraryBody.jsx', 'default', libProps({ role: 'student', admin: false, documents: [], visible: [], counts: null, visibleCollections: COLLECTIONS }), true)
  assert.doesNotMatch(student, /stack__n|stack__share/)
  assert.match(student, /class="dossiers"/)
})

test('analytics: outcomes are one proportional bar with real counts and shares', async () => {
  const out = await body({ knowledge, queries, feedback: feedbackEmpty, usage })
  assert.match(out, /class="spectrum__bar"/)
  assert.match(out, /Answered: 3; Needs review: 1; Refused: 2/)
  assert.match(out, />50%</)
  assert.match(out, /class="report"/)
})

test('saved answers: a two-pane reader lists every question and opens the first one', async () => {
  const second = { ...SAVED, traceId: 't2', question: 'When does the library close?', answer: 'At 8 pm.', citations: [] }
  const out = await html('/src/pages/SavedPage.jsx', 'SavedBody', savedProps({ items: [SAVED, second], visible: [SAVED, second] }), true)
  assert.match(out, /class="reader"/)
  assert.match(out, /aria-label="Saved questions"/)
  assert.match(out, /When does the library close\?/)
  assert.match(out, /aria-current="true"/)
  assert.match(out, /It is 75 percent\./)
  assert.doesNotMatch(out, /At 8 pm\./)           // only the selected answer is open
})
