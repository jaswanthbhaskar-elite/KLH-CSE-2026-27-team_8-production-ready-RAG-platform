import assert from 'node:assert/strict'
import test, { after } from 'node:test'

import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'

import { createAlertsApi, normalizeNotification } from '../src/api/alerts.js'
import { createClient } from '../src/api/client.js'
import { CATEGORIES, PRIORITIES, STATUS_FILTERS, badgeText, categoryMeta, validateDraft } from '../src/utils/alerts.js'
import { navGroups } from '../src/utils/nav.js'
import { fakeFetch, fakeResponse } from './helpers.js'
import { closeRenderer, load } from './render.js'

after(closeRenderer)

const api = (handler) => {
  const fetchImpl = fakeFetch(handler)
  return { api: createAlertsApi(createClient({ baseUrl: '/api', fetchImpl, getCsrfToken: () => 'csrf' })), fetchImpl }
}

const NOTE = { notification_id: 'n1', category: 'attendance', priority: 'high', title: 'Low attendance: 62%', message: 'Your attendance is 62%.', sender_name: 'Dr. Admin', created_at: '2026-12-14T08:00:00Z', read: false, read_at: null, source: 'manual' }

async function page(name, exportName, props) {
  const mod = await load(`/src/pages/${name}.jsx`)
  return renderToStaticMarkup(createElement(MemoryRouter, null, createElement(mod[exportName], props)))
}

test('nav: Notifications is for students only, Student alerts for administrators only', () => {
  const ids = (role) => navGroups(role).flatMap((g) => g.items.map((i) => i.id))
  assert.ok(ids('student').includes('notifications') && !ids('student').includes('alerts'))
  assert.ok(ids('admin').includes('alerts') && !ids('admin').includes('notifications'))
  assert.ok(!ids('researcher').includes('notifications') && !ids('researcher').includes('alerts'))
})

test('helpers: six categories, three priorities, three filters, badge text', () => {
  assert.deepEqual(CATEGORIES.map((c) => c.id), ['attendance', 'assignments', 'examinations', 'academic_performance', 'timetable', 'general'])
  assert.deepEqual(PRIORITIES.map((p) => p.id), ['low', 'medium', 'high'])
  assert.deepEqual(STATUS_FILTERS.map((f) => f.id), ['all', 'unread', 'read'])
  assert.equal(categoryMeta('general').label, 'General Announcements')
  assert.equal(badgeText(0), null)
  assert.equal(badgeText(-2), null)
  assert.equal(badgeText(3), '3')
  assert.equal(badgeText(120), '99+')
  assert.equal(badgeText('5'), null)
})

test('validateDraft mirrors the server rules', () => {
  const ok = { studentIds: ['KLH-DEMO-001'], category: 'general', priority: 'low', title: 'Notice', message: 'Library closes early.' }
  assert.deepEqual(validateDraft(ok), [])
  assert.equal(validateDraft({ ...ok, studentIds: [] }).length, 1)
  assert.equal(validateDraft({ ...ok, category: 'spam' }).length, 1)
  assert.equal(validateDraft({ ...ok, title: ' a ' }).length, 1)
  assert.equal(validateDraft({ ...ok, message: 'x'.repeat(1001) }).length, 1)
  assert.ok(validateDraft({ studentIds: [], category: '', priority: '', title: '', message: '' }).length >= 5)
})

test('API: a student reads only through /notifications and nothing is invented', async () => {
  const { api: a, fetchImpl } = api((url, init) => {
    if (url.includes('/notifications/unread-count')) return fakeResponse(200, { unread: 4 })
    if (url.includes('/read-all')) return fakeResponse(200, { updated: 2 })
    if (url.endsWith('/read')) return fakeResponse(200, { notification: NOTE })
    return fakeResponse(200, { notifications: [NOTE, { notification_id: 'n2' }, 'junk'], total: 3, unread: 1, matching: 3, linked: true })
  })
  const mine = await a.mine({ status: 'unread' })
  assert.equal(fetchImpl.calls[0].url, '/api/notifications?status=unread&limit=50&offset=0')
  assert.equal(mine.notifications.length, 3)
  assert.deepEqual(mine.notifications[0], { id: 'n1', category: 'attendance', priority: 'high', title: 'Low attendance: 62%', message: 'Your attendance is 62%.', sender: 'Dr. Admin', createdAt: '2026-12-14T08:00:00Z', read: false, source: 'manual', studentId: '', studentName: '' })
  assert.equal(mine.notifications[1].title, '')            // missing fields stay empty, never filled in
  assert.equal(mine.notifications[2].id, '')
  assert.equal(await a.unreadCount(), 4)
  await a.markRead({ id: 'a b' })
  assert.equal(fetchImpl.calls.at(-1).url, '/api/notifications/a%20b/read')
  assert.equal(fetchImpl.calls.at(-1).init.method, 'POST')
  assert.equal(fetchImpl.calls.at(-1).init.headers['X-CSRF-Token'], 'csrf')
  assert.equal((await a.markAllRead()).updated, 2)
})

test('API: an administrator sends only recipients, category, priority, title and message', async () => {
  const { api: a, fetchImpl } = api(() => fakeResponse(201, { created: 1, notification_ids: ['x'] }))
  await a.create({ studentIds: ['KLH-DEMO-001'], category: 'general', priority: 'low', title: 'T', message: 'M', sender: 'Forged', userId: 'u' })
  const sent = JSON.parse(fetchImpl.calls[0].init.body)
  assert.deepEqual(Object.keys(sent).sort(), ['category', 'message', 'priority', 'student_ids', 'title'])
  assert.equal(fetchImpl.calls[0].url, '/api/admin/alerts/notifications')
  await a.decideSuggestions({ ids: ['i'], approve: true })
  assert.equal(fetchImpl.calls.at(-1).url, '/api/admin/alerts/suggestions/approve')
  assert.deepEqual(JSON.parse(fetchImpl.calls.at(-1).init.body), { suggestion_ids: ['i'] })
  await a.decideSuggestions({ ids: ['i'], approve: false })
  assert.equal(fetchImpl.calls.at(-1).url, '/api/admin/alerts/suggestions/dismiss')
  await a.setThreshold({ value: 80 })
  assert.deepEqual(JSON.parse(fetchImpl.calls.at(-1).init.body), { attendance_threshold: 80 })
})

test('API: server refusals become readable errors', async () => {
  const { api: a } = api(() => fakeResponse(403, { status: 'refused', error_code: 'not_student', reason: "Notifications are for student accounts. Role 'admin' has none.", trace_id: 't' }))
  await assert.rejects(a.mine(), (e) => e.code === 'not_student' && /student accounts/.test(e.message))
})

test('normalizeNotification tolerates junk', () => {
  assert.equal(normalizeNotification(null).category, 'general')
  assert.equal(normalizeNotification({ read: 'yes' }).read, false)
})

test('inbox: cards show category, priority, title, message, sender, time and unread state', async () => {
  const items = [normalizeNotification(NOTE), normalizeNotification({ ...NOTE, notification_id: 'n2', read: true, title: 'Older notice', category: 'general', priority: 'low' })]
  const out = await page('NotificationsPage', 'NotificationsBody', { status: 'ready', data: { linked: true, unread: 1, notifications: items }, filter: 'all', onFilter() {}, onRetry() {}, onRead() {}, onReadAll() {} })
  assert.match(out, /Attendance/)
  assert.match(out, /High priority/)
  assert.match(out, /Low attendance: 62%/)
  assert.match(out, /Your attendance is 62%\./)
  assert.match(out, /From Dr\. Admin/)
  assert.match(out, /<time /)
  assert.match(out, /Mark as read/)                       // only the unread one has it
  assert.equal((out.match(/Mark as read/g) ?? []).length, 1)       // only the unread card has the button
  assert.match(out, /note--unread/)
  assert.match(out, /note--read/)
  for (const label of ['All', 'Unread', 'Read']) assert.match(out, new RegExp(`>${label}<`))
})

test('inbox: Mark all as read is disabled with nothing unread; empty, unlinked, loading and error states', async () => {
  const base = { onFilter() {}, onRetry() {}, onRead() {}, onReadAll() {}, filter: 'all' }
  const none = await page('NotificationsPage', 'NotificationsBody', { ...base, status: 'ready', data: { linked: true, unread: 0, notifications: [] } })
  assert.match(none, /disabled=""[^>]*>[^<]*<?[^]*Mark all as read/)
  assert.match(none, /No notifications yet/)
  const caught = await page('NotificationsPage', 'NotificationsBody', { ...base, filter: 'unread', status: 'ready', data: { linked: true, unread: 0, notifications: [] } })
  assert.match(caught, /all caught up/)
  const unlinked = await page('NotificationsPage', 'NotificationsBody', { ...base, status: 'ready', data: { linked: false, unread: 0, notifications: [] } })
  assert.match(unlinked, /No student record is linked/)
  assert.match(await page('NotificationsPage', 'NotificationsBody', { ...base, status: 'loading', data: null }), /Loading notifications/)
  const err = await page('NotificationsPage', 'NotificationsBody', { ...base, status: 'error', data: null, error: { message: 'Boom' } })
  assert.match(err, /Boom/)
  assert.match(err, /Try again/)
})

const STUDENT = { student_id: 'KLH-DEMO-001', full_name: 'Aarav Reddy', email: 'klh-demo-001@demo.klh.example', program: 'B.Tech CSE', section: 'CSE-A', year_of_study: 2, attendance_pct: 62, overdue_assignments: 0, exam_registration: 'complete', internal_marks_pct: 71, credits_earned: 40, credits_required: 40, is_synthetic: true, linked: false, linked_email: null, unread: 0, flags: [{ category: 'attendance', label: 'Attendance 62% is below 75%' }] }

test('admin: the student table is labelled as demo data and shows status and alert flags', async () => {
  const none = { ...STUDENT, student_id: 'KLH-DEMO-009', full_name: 'Arjun Patel', attendance_pct: 95, flags: [] }
  const out = await page('StudentAlertsPage', 'StudentTable', { students: [STUDENT, none], onLink() {}, onCompose() {} })
  assert.match(out, /Aarav Reddy/)
  assert.match(out, /Demo/)
  assert.match(out, /62%/)
  assert.match(out, /Attendance 62% is below 75%/)
  assert.match(out, /No alerts/)
  assert.match(out, /Link account/)
  const notice = await page('StudentAlertsPage', 'DemoNotice', {})
  assert.match(notice, /Synthetic demo data/)
})

test('admin: suggestions need approval and say so; empty state when none', async () => {
  const s = { suggestion_id: 's1', student_id: 'KLH-DEMO-001', student_name: 'Aarav Reddy', priority: 'high', title: 'Low attendance: 62%', message: 'Please attend.', attendance_pct: 62, threshold_pct: 75 }
  const out = await page('StudentAlertsPage', 'SuggestionList', { suggestions: [s], threshold: 75, onDecide() {}, busy: false })
  assert.match(out, /Approve and send/)
  assert.match(out, /Dismiss/)
  assert.match(out, /Not sent\. It is sent only if you approve it\./)
  assert.match(await page('StudentAlertsPage', 'SuggestionList', { suggestions: [], threshold: 75, onDecide() {}, busy: false }), /No attendance alerts to review/)
})

test('admin: the compose form offers every category, priority and student, and shows validation problems', async () => {
  const draft = { studentIds: ['KLH-DEMO-001'], category: 'general', priority: 'medium', title: '', message: '' }
  const out = await page('StudentAlertsPage', 'ComposeForm', { students: [STUDENT], draft, onChange() {}, onSubmit() {}, busy: false, problems: ['The title needs at least 3 characters.'] })
  for (const c of CATEGORIES) assert.match(out, new RegExp(c.label))
  for (const p of PRIORITIES) assert.match(out, new RegExp(`>${p.label}<`))
  assert.match(out, /Aarav Reddy/)
  assert.match(out, /Send to 1 student/)
  assert.match(out, /The title needs at least 3 characters\./)
})

test('navigation: the admin item is "User & Access Management" and Student alerts stays separate', async () => {
  const items = navGroups('admin').flatMap((g) => g.items)
  assert.equal(items.find((i) => i.id === 'users').label, 'User & Access Management')
  assert.equal(items.find((i) => i.id === 'alerts').label, 'Student alerts')
  assert.equal(items.filter((i) => /^Users?$/.test(i.label)).length, 0)
  const nav = await load('/src/utils/nav.js')
  assert.equal(nav.pageTitle('/users'), 'User & Access Management')
  assert.equal(nav.pageTitle('/student-alerts'), 'Student alerts')
})

test('student table: every cell is labelled for the stacked layout and the link state is shown without clipping the actions', async () => {
  const linked = { ...STUDENT, student_id: 'KLH-DEMO-008', full_name: 'Jaswanth Bhaskar', linked: true, linked_email: 'jaswanthbhaskar@klh.edu.in', attendance_pct: 71 }
  const out = await page('StudentAlertsPage', 'StudentTable', { students: [linked, STUDENT], onLink() {}, onCompose() {} })
  for (const label of ['Programme', 'Attendance', 'Assignments', 'Exam registration', 'Internal marks', 'Credits', 'Alerts', 'Actions']) assert.match(out, new RegExp(`data-label="${label}"`))
  assert.match(out, /Jaswanth Bhaskar/)
  assert.doesNotMatch(out, /Meera/)
  assert.match(out, /Notify/)
  assert.match(out, /sa-linked[^>]*>jaswanthbhaskar@klh\.edu\.in</)
  assert.match(out, />Link account</)
  assert.match(out, /<th scope="col">Student/)
})

test('responsive styles: the table becomes cards on narrow screens', async () => {
  const { readFile } = await import('node:fs/promises')
  const css = await readFile(new URL('../src/styles/alerts.css', import.meta.url), 'utf8')
  assert.match(css, /@media \(max-width: 1100px\)[^]*\.sa-table td\[data-label\]::before \{ content: attr\(data-label\)/)
  assert.match(css, /\.sa-table td\.sa-actions \{ display: flex; flex-direction: row; flex-wrap: wrap/)
})

test('inbox: a notification about the renamed student shows the stored text and sender unchanged', async () => {
  const item = normalizeNotification({ ...NOTE, title: 'Low attendance: 71%', message: 'Hello Jaswanth, your attendance is 71%, which is below the required 75%.' })
  const out = await page('NotificationsPage', 'NotificationCard', { item, onRead() {}, busy: false })
  assert.match(out, /Hello Jaswanth, your attendance is 71%/)
  assert.doesNotMatch(out, /Meera/)
})
