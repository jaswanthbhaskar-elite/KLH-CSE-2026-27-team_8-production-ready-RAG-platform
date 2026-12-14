import assert from 'node:assert/strict'
import { test } from 'node:test'

import { filterSaved, findConversationForTrace, isSaveable, saveableTraceIds } from '../src/utils/answers.js'
import {
  barPercent, dailyBars, donutArcs, formatPercent, hasAnyCollectedDay, maxOf, reasonLabel, sectionStatus,
} from '../src/utils/analytics.js'
import { MemoryStorage } from './helpers.js'

const answered = (traceId, extra = {}) => ({ role: 'assistant', state: 'done', response: { status: 'answered', answer: 'It is 75 percent.', traceId, ...extra } })

test('only a finished, answered response with a trace id can be saved', () => {
  assert.equal(isSaveable(answered('t1')), true)
  assert.equal(isSaveable({ ...answered('t1'), state: 'pending' }), false)
  assert.equal(isSaveable(answered('t1', { status: 'refused' })), false)
  assert.equal(isSaveable(answered('t1', { status: 'needs_review' })), false)
  assert.equal(isSaveable(answered('t1', { answer: null })), false)
  assert.equal(isSaveable(answered(null)), false)
  assert.equal(isSaveable({ role: 'user', content: 'hi' }), false)
})

test('saveable ids and the conversation lookup', () => {
  const convA = { id: 'a', messages: [{ role: 'user' }, answered('t1'), answered('t2', { status: 'refused' })] }
  const convB = { id: 'b', messages: [answered('t3')] }
  assert.deepEqual(saveableTraceIds(convA), ['t1'])
  assert.equal(findConversationForTrace([convA, convB], 't3').id, 'b')
  assert.equal(findConversationForTrace([convA, convB], 'gone'), null)
  assert.equal(findConversationForTrace([convA], null), null)
})

test('search over saved answers covers question, answer and file names', () => {
  const items = [
    { question: 'Minimum attendance?', answer: '75 percent', citations: [{ filename: 'policy.txt' }] },
    { question: 'Library hours?', answer: 'Until 9 pm', citations: [{ filename: 'campus.pdf' }] },
  ]
  assert.equal(filterSaved(items, '').length, 2)
  assert.equal(filterSaved(items, 'ATTEND').length, 1)
  assert.equal(filterSaved(items, '9 pm').length, 1)
  assert.equal(filterSaved(items, 'campus').length, 1)
  assert.equal(filterSaved(items, 'zzz').length, 0)
})

test('bar maths never divides by zero or exceeds 100', () => {
  assert.equal(barPercent(5, 10), 50)
  assert.equal(barPercent(0, 10), 0)
  assert.equal(barPercent(5, 0), 0)
  assert.equal(barPercent(20, 10), 100)
  assert.equal(barPercent(NaN, 10), 0)
  assert.equal(maxOf([]), 0)
  assert.equal(maxOf([2, null, 7]), 7)
})

test('daily bars: uncollected days are unknown, collected empty days are real zeros', () => {
  const daily = [
    { date: '2026-11-27', total: null, answered: null, refused: null, needs_review: null },
    { date: '2026-11-28', total: 0, answered: 0, refused: 0, needs_review: 0 },
    { date: '2026-11-29', total: 4, answered: 2, refused: 1, needs_review: 1 },
  ]
  const bars = dailyBars(daily, 100)
  assert.equal(bars[0].unknown, true)
  assert.equal(bars[0].total, null)
  assert.equal(bars[1].unknown, false)
  assert.equal(bars[1].total, 0)
  assert.equal(bars[2].height, 100)
  assert.deepEqual(bars[2].segments.map((s) => s.height), [50, 25, 25])
  assert.equal(hasAnyCollectedDay(daily), true)
  assert.equal(hasAnyCollectedDay([daily[0]]), false)
  assert.equal(hasAnyCollectedDay([]), false)
})

test('donut arcs add up to the whole ring and skip empty parts', () => {
  assert.deepEqual(donutArcs([{ label: 'a', value: 0 }]), [])
  const arcs = donutArcs([{ label: 'a', value: 3 }, { label: 'b', value: 1 }, { label: 'c', value: 0 }])
  assert.equal(arcs.length, 2)
  assert.equal(arcs[0].fraction, 0.75)
  const lengths = arcs.map((a) => Number(a.dash.split(' ')[0]))
  assert.ok(Math.abs(lengths[0] + lengths[1] - 2 * Math.PI * 42) < 1e-9)
  assert.ok(arcs[1].offset < 0 && arcs[0].offset === 0 - 0)
})

test('labels and percentages', () => {
  assert.equal(formatPercent(0.6667, 0), '67%')
  assert.equal(formatPercent(null), '-')
  assert.equal(reasonLabel('insufficient_context'), 'Not enough information')
  assert.equal(reasonLabel('some_new_code'), 'some new code')
  assert.equal(sectionStatus(undefined), 'loading')
  assert.equal(sectionStatus({ status: 'error' }), 'error')
  assert.equal(sectionStatus({ status: 'ready' }), 'ready')
})

// ------------------------------------------------------------- redesign helpers
import { navGroups, isActivePath, pageTitle } from '../src/utils/nav.js'
import { collectionCounts, firstName, greeting, groupByDay, recentActivity, sessionStats } from '../src/utils/home.js'
import { filterCollections, filterDocuments, sortDocuments, fileKind } from '../src/utils/library.js'
import { lastDays } from '../src/utils/analytics.js'

test('nav: admin-only links appear only for administrators', () => {
  const ids = (role) => navGroups(role).flatMap((g) => g.items.map((i) => i.id))
  assert.deepEqual(ids('student'), ['home', 'chat', 'library', 'saved', 'notifications'])      // students also get their notification inbox
  assert.deepEqual(ids('researcher'), ['home', 'chat', 'library', 'saved'])
  assert.deepEqual(ids('admin'), ['home', 'chat', 'library', 'saved', 'analytics', 'investigate', 'documents', 'alerts', 'users'])
  assert.deepEqual(ids('nobody'), ['home', 'chat', 'library', 'saved'])
})

test('nav: active item and titles follow the path', () => {
  const item = (id) => navGroups('admin').flatMap((g) => g.items).find((i) => i.id === id)
  assert.equal(isActivePath(item('home'), '/'), true)
  assert.equal(isActivePath(item('home'), '/chat'), false)
  assert.equal(isActivePath(item('chat'), '/c/abc'), true)
  assert.equal(isActivePath(item('library'), '/library'), true)
  assert.equal(pageTitle('/analytics'), 'Analytics')
  assert.equal(pageTitle('/c/abc'), 'Chat')
  assert.equal(pageTitle('/'), 'Home')
})

test('home: greeting, first name and counts use only real input', () => {
  assert.equal(greeting(8), 'Good morning')
  assert.equal(greeting(14), 'Good afternoon')
  assert.equal(greeting(20), 'Good evening')
  assert.equal(greeting(NaN), 'Welcome')
  assert.equal(firstName('  Asha Rao '), 'Asha')
  assert.equal(firstName(null), '')
  const counts = collectionCounts([{ knowledge_scope: 'course_materials' }, { knowledge_scope: 'course_materials' }, { knowledge_scope: 'nope' }])
  assert.equal(counts.course_materials, 2)
  assert.equal(counts.research_documents, 0)
  assert.deepEqual(sessionStats([{ messages: [{ role: 'user' }, { role: 'assistant' }] }, { messages: [{ role: 'user' }, { role: 'user' }] }]), { chats: 2, questions: 3 })
})

test('home: recent activity merges chats and saved answers newest first, skips empty chats', () => {
  const chats = [
    { id: 'a', title: 'Old chat', updatedAt: '2026-11-01T00:00:00Z', messages: [{}] },
    { id: 'b', title: 'Empty', updatedAt: '2026-12-01T00:00:00Z', messages: [] },
  ]
  const saved = [{ traceId: 't', question: 'Saved q', savedAt: '2026-11-20T00:00:00Z' }]
  const out = recentActivity(chats, saved)
  assert.deepEqual(out.map((i) => i.title), ['Saved q', 'Old chat'])
  assert.equal(out[1].to, '/c/a')
  assert.equal(recentActivity(chats, saved, 1).length, 1)
})

test('library: search, collection and type filters; sorting', () => {
  const docs = [
    { document_id: '1', filename: 'Rules.pdf', knowledge_scope: 'academic_regulations', file_type: 'pdf', uploaded_at: '2026-11-01', file_size_bytes: 5 },
    { document_id: '2', filename: 'notes.txt', knowledge_scope: 'course_materials', file_type: '.txt', uploaded_at: '2026-11-05', file_size_bytes: 50 },
  ]
  assert.equal(fileKind(docs[1]), 'TXT')
  assert.equal(filterDocuments(docs, { query: 'rul' }).length, 1)
  assert.equal(filterDocuments(docs, { scope: 'course_materials' })[0].document_id, '2')
  assert.equal(filterDocuments(docs, { kind: 'PDF' })[0].document_id, '1')
  assert.equal(filterDocuments(docs, {}).length, 2)
  assert.equal(sortDocuments(docs, 'newest')[0].document_id, '2')
  assert.equal(sortDocuments(docs, 'name')[0].document_id, '2')
  assert.equal(sortDocuments(docs, 'size')[0].document_id, '2')
  assert.equal(filterCollections([{ label: 'Course materials', hint: 'Syllabi' }], 'syll').length, 1)
})

test('analytics: the period filter narrows the series without inventing days', () => {
  const daily = Array.from({ length: 14 }, (_, i) => ({ date: `d${i}`, total: i }))
  assert.equal(lastDays(daily, 7).length, 7)
  assert.equal(lastDays(daily, 7)[0].date, 'd7')
  assert.equal(lastDays(daily.slice(0, 3), 7).length, 3)
  assert.deepEqual(lastDays(null, 7), [])
})

test('groupByDay: groups newest-first activity under Today, Yesterday and dates, keeping order', () => {
  const now = new Date(2026, 11, 3, 15, 0)
  const at = (d, h) => new Date(2026, 11, d, h).toISOString()
  const groups = groupByDay([{ id: 'a', at: at(3, 9) }, { id: 'b', at: at(3, 1) }, { id: 'c', at: at(2, 20) }, { id: 'd', at: at(28 - 30 + 1, 5) }], now)
  assert.deepEqual(groups.map((g) => g.label).slice(0, 2), ['Today', 'Yesterday'])
  assert.deepEqual(groups[0].items.map((i) => i.id), ['a', 'b'])
  assert.equal(groups.length, 3)
  assert.deepEqual(groupByDay([], now), [])
  assert.equal(groupByDay([{ id: 'x', at: 'not a date' }], now)[0].label, 'Earlier')
})
