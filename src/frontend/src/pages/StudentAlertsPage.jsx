import { BellRing, Check, Link2, RefreshCw, Send, X } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { useOutletContext } from 'react-router-dom'

import { alertsApi } from '../api/index.js'
import Badge from '../components/common/Badge.jsx'
import Banner from '../components/common/Banner.jsx'
import Button from '../components/common/Button.jsx'
import EmptyState from '../components/common/EmptyState.jsx'
import Skeleton from '../components/common/Skeleton.jsx'
import TopBar from '../components/layout/TopBar.jsx'
import { useToast } from '../context/ToastContext.jsx'
import { CATEGORIES, PRIORITIES, categoryMeta, priorityMeta, validateDraft } from '../utils/alerts.js'
import { formatRelativeTime, plural } from '../utils/format.js'

const TABS = [
  { id: 'students', label: 'Students' },
  { id: 'suggestions', label: 'Suggested alerts' },
  { id: 'compose', label: 'New notification' },
  { id: 'sent', label: 'Sent' },
]

export function DemoNotice({ children }) {
  return <Banner tone="warn">{children ?? 'Synthetic demo data: these ten students are fictional, not real people.'}</Banner>
}

export function StudentTable({ students, onLink, onCompose }) {
  return (
    <div className="sa-table-wrap">
      <table className="sa-table">
        <thead>
          <tr><th scope="col">Student</th><th>Programme</th><th>Attendance</th><th>Assignments</th><th>Exam reg.</th><th>Internal</th><th>Credits</th><th>Alerts</th><th><span className="sr-only">Actions</span></th></tr>
        </thead>
        <tbody>
          {students.map((s) => (
            <tr key={s.student_id}>
              <th scope="row">
                <span className="sa-name">{s.full_name}</span>
                <span className="sa-sub">{s.student_id} · {s.email}</span>
                {s.is_synthetic ? <Badge tone="warn" title="Fictional student">Demo</Badge> : null}
              </th>
              <td data-label="Programme">{s.program}<span className="sa-sub">{s.section} · year {s.year_of_study}</span></td>
              <td data-label="Attendance" className={s.flags.some((f) => f.category === 'attendance') ? 'sa-bad' : ''}>{s.attendance_pct}%</td>
              <td data-label="Assignments" className={s.overdue_assignments > 0 ? 'sa-bad' : ''}>{s.overdue_assignments > 0 ? `${s.overdue_assignments} overdue` : 'None'}</td>
              <td data-label="Exam registration" className={s.exam_registration === 'pending' ? 'sa-bad' : ''}>{s.exam_registration === 'pending' ? 'Pending' : 'Complete'}</td>
              <td data-label="Internal marks">{s.internal_marks_pct}%</td>
              <td data-label="Credits">{s.credits_earned}/{s.credits_required}</td>
              <td data-label="Alerts">
                {s.flags.length === 0 ? <Badge tone="success">No alerts</Badge> : (
                  <ul className="sa-flags">{s.flags.map((f) => <li key={f.label}><Badge tone={categoryMeta(f.category).tone}>{f.label}</Badge></li>)}</ul>
                )}
                {s.unread > 0 ? <span className="sa-sub">{s.unread} unread sent</span> : null}
              </td>
              <td className="sa-actions" data-label="Actions">
                <Button size="sm" icon={Send} onClick={() => onCompose(s.student_id)}>Notify</Button>
                <Button size="sm" icon={Link2} onClick={() => onLink(s)} title={s.linked ? `Linked to ${s.linked_email}` : 'Link a student account to this record'}>{s.linked ? 'Linked' : 'Link account'}</Button>
                {s.linked ? <span className="sa-sub sa-linked">{s.linked_email}</span> : null}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function SuggestionList({ suggestions, threshold, onDecide, busy }) {
  if (suggestions.length === 0) {
    return <EmptyState icon={BellRing} title="No attendance alerts to review">No student is below the {threshold}% threshold, or every suggestion has been decided.</EmptyState>
  }
  return (
    <ul className="sa-suggest" aria-label="Suggested attendance alerts">
      {suggestions.map((g) => (
        <li key={g.suggestion_id} className="sa-suggest__item">
          <div>
            <div className="sa-suggest__top"><strong>{g.student_name}</strong><Badge tone="warn">{g.attendance_pct}% (threshold {g.threshold_pct}%)</Badge><Badge tone={priorityMeta(g.priority).tone}>{priorityMeta(g.priority).label}</Badge></div>
            <p className="sa-suggest__title">{g.title}</p>
            <p className="sa-suggest__msg">{g.message}</p>
            <p className="sa-sub">Not sent. It is sent only if you approve it.</p>
          </div>
          <div className="sa-suggest__actions">
            <Button size="sm" variant="primary" icon={Check} disabled={busy} onClick={() => onDecide([g.suggestion_id], true)}>Approve and send</Button>
            <Button size="sm" icon={X} disabled={busy} onClick={() => onDecide([g.suggestion_id], false)}>Dismiss</Button>
          </div>
        </li>
      ))}
    </ul>
  )
}

export function ComposeForm({ students, draft, onChange, onSubmit, busy, problems }) {
  const toggle = (id) => onChange({ ...draft, studentIds: draft.studentIds.includes(id) ? draft.studentIds.filter((x) => x !== id) : [...draft.studentIds, id] })
  return (
    <form className="sa-form" onSubmit={(e) => { e.preventDefault(); onSubmit() }} noValidate>
      <fieldset className="sa-form__who">
        <legend>Recipients</legend>
        <div className="sa-form__quick">
          <Button size="sm" onClick={() => onChange({ ...draft, studentIds: students.map((s) => s.student_id) })}>Select all</Button>
          <Button size="sm" onClick={() => onChange({ ...draft, studentIds: [] })}>Clear</Button>
        </div>
        {students.map((s) => (
          <label key={s.student_id} className={`sa-pick ${draft.studentIds.includes(s.student_id) ? 'sa-pick--on' : ''}`}>
            <input type="checkbox" checked={draft.studentIds.includes(s.student_id)} onChange={() => toggle(s.student_id)} />
            <span>{s.full_name}<small>{s.student_id} · {s.section}</small></span>
          </label>
        ))}
      </fieldset>
      <div className="sa-form__fields">
        <label className="form-field__label" htmlFor="sa-category">Category</label>
        <select id="sa-category" className="form-field__input" value={draft.category} onChange={(e) => onChange({ ...draft, category: e.target.value })}>
          {CATEGORIES.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
        </select>
        <label className="form-field__label" htmlFor="sa-priority">Priority</label>
        <select id="sa-priority" className="form-field__input" value={draft.priority} onChange={(e) => onChange({ ...draft, priority: e.target.value })}>
          {PRIORITIES.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
        </select>
        <label className="form-field__label" htmlFor="sa-title">Title</label>
        <input id="sa-title" className="form-field__input" value={draft.title} maxLength={120} onChange={(e) => onChange({ ...draft, title: e.target.value })} />
        <label className="form-field__label" htmlFor="sa-message">Message</label>
        <textarea id="sa-message" className="form-field__input sa-form__text" rows={5} maxLength={1000} value={draft.message} onChange={(e) => onChange({ ...draft, message: e.target.value })} />
        <p className="sa-sub">{draft.message.length}/1000. The sender shown to students is your own account.</p>
        {problems.length > 0 ? <ul className="sa-problems" role="alert">{problems.map((p) => <li key={p}>{p}</li>)}</ul> : null}
        <Button type="submit" variant="primary" icon={Send} disabled={busy}>Send to {plural(draft.studentIds.length, 'student')}</Button>
      </div>
    </form>
  )
}

export function SentList({ items }) {
  if (items.length === 0) return <EmptyState icon={Send} title="Nothing sent yet">Notifications you send appear here.</EmptyState>
  return (
    <ul className="sa-sent" aria-label="Sent notifications">
      {items.map((n) => (
        <li key={n.id} className="sa-sent__item">
          <div className="sa-suggest__top"><strong>{n.studentName}</strong><Badge tone={categoryMeta(n.category).tone}>{categoryMeta(n.category).label}</Badge><Badge tone={priorityMeta(n.priority).tone}>{priorityMeta(n.priority).label}</Badge><Badge tone={n.read ? 'success' : 'neutral'}>{n.read ? 'Read' : 'Unread'}</Badge></div>
          <p className="sa-suggest__title">{n.title}</p>
          <p className="sa-sub">{formatRelativeTime(n.createdAt)}{n.source === 'attendance_suggestion' ? ' · approved attendance suggestion' : ''}</p>
        </li>
      ))}
    </ul>
  )
}

const EMPTY_DRAFT = { studentIds: [], category: 'general', priority: 'medium', title: '', message: '' }

export default function StudentAlertsPage() {
  const { openNav } = useOutletContext()
  const toast = useToast()
  const [tab, setTab] = useState('students')
  const [state, setState] = useState({ status: 'loading', students: [], threshold: 75, notice: '', error: null })
  const [suggestions, setSuggestions] = useState([])
  const [sent, setSent] = useState([])
  const [draft, setDraft] = useState(EMPTY_DRAFT)
  const [problems, setProblems] = useState([])
  const [busy, setBusy] = useState(false)
  const [thresholdText, setThresholdText] = useState('75')

  const load = useCallback(async () => {
    setState((s) => ({ ...s, status: 'loading', error: null }))
    try {
      const [students, sug, list] = await Promise.all([alertsApi.students(), alertsApi.suggestions(), alertsApi.sent()])
      setState({ status: 'ready', students: students.students ?? [], threshold: students.attendance_threshold, notice: students.demo_notice ?? '', error: null })
      setThresholdText(String(students.attendance_threshold))
      setSuggestions(sug.suggestions)
      setSent(list)
    } catch (error) {
      setState((s) => ({ ...s, status: 'error', error }))
    }
  }, [])

  useEffect(() => { load() }, [load])

  async function send() {
    const found = validateDraft(draft)
    setProblems(found)
    if (found.length) return
    setBusy(true)
    try {
      const r = await alertsApi.create({ studentIds: draft.studentIds, category: draft.category, priority: draft.priority, title: draft.title.trim(), message: draft.message.trim() })
      toast.success(`Sent to ${plural(r.created, 'student')}.`)
      setDraft(EMPTY_DRAFT)
      await load()
      setTab('sent')
    } catch (error) {
      toast.error(error?.message ?? 'The notification could not be sent.')
    } finally {
      setBusy(false)
    }
  }

  async function decide(ids, approve) {
    setBusy(true)
    try {
      await alertsApi.decideSuggestions({ ids, approve })
      toast.success(approve ? 'Alert approved and sent.' : 'Suggestion dismissed.')
      await load()
    } catch (error) {
      toast.error(error?.message ?? 'The decision could not be saved.')
      await load()
    } finally {
      setBusy(false)
    }
  }

  async function saveThreshold() {
    const value = Number(thresholdText)
    if (!Number.isFinite(value) || value < 1 || value > 100) return toast.error('Enter a threshold between 1 and 100.')
    try {
      await alertsApi.setThreshold({ value })
      toast.success(`Attendance threshold set to ${value}%.`)
      await load()
    } catch (error) {
      toast.error(error?.message ?? 'The threshold could not be saved.')
    }
  }

  async function link(student) {
    const email = window.prompt(`Student account email to link to ${student.full_name} (leave empty to unlink):`, student.linked_email ?? '')
    if (email === null) return
    try {
      await alertsApi.linkStudent({ studentId: student.student_id, email: email.trim() })
      toast.success(email.trim() ? 'Account linked.' : 'Account unlinked.')
      await load()
    } catch (error) {
      toast.error(error?.message ?? 'The account could not be linked.')
    }
  }

  return (
    <>
      <TopBar onMenu={openNav} title="Student alerts" subtitle="Student records, attendance, account linking and notifications">
        <Button size="sm" icon={RefreshCw} onClick={load}>Refresh</Button>
      </TopBar>
      <div className="page">
        <div className="page__inner sa">
          <DemoNotice>{state.notice || undefined}</DemoNotice>
          <div className="sa-bar">
            <div role="tablist" aria-label="Student alerts" className="tabs">
              {TABS.map((t) => (
                <button key={t.id} type="button" role="tab" aria-selected={tab === t.id} className={`tabs__tab ${tab === t.id ? 'tabs__tab--active' : ''}`} onClick={() => setTab(t.id)}>
                  {t.label}
                  {t.id === 'suggestions' && suggestions.length > 0 ? <span className="tabs__count tabs__count--alert">{suggestions.length}</span> : null}
                </button>
              ))}
            </div>
            <div className="sa-threshold">
              <label htmlFor="sa-threshold">Attendance threshold %</label>
              <input id="sa-threshold" className="form-field__input" inputMode="decimal" value={thresholdText} onChange={(e) => setThresholdText(e.target.value)} />
              <Button size="sm" onClick={saveThreshold}>Save</Button>
            </div>
          </div>

          {state.status === 'loading' ? <div className="note-skeleton" role="status" aria-label="Loading students"><Skeleton height={64} /><Skeleton height={64} /><Skeleton height={64} /></div> : null}
          {state.status === 'error' ? <Banner tone="danger" role="alert" actions={<Button size="sm" onClick={load}>Try again</Button>}>{state.error?.message ?? 'Student records could not be loaded.'}</Banner> : null}
          {state.status === 'ready' && tab === 'students' ? <StudentTable students={state.students} onLink={link} onCompose={(id) => { setDraft({ ...EMPTY_DRAFT, studentIds: [id] }); setTab('compose') }} /> : null}
          {state.status === 'ready' && tab === 'suggestions' ? <SuggestionList suggestions={suggestions} threshold={state.threshold} onDecide={decide} busy={busy} /> : null}
          {state.status === 'ready' && tab === 'compose' ? <ComposeForm students={state.students} draft={draft} onChange={setDraft} onSubmit={send} busy={busy} problems={problems} /> : null}
          {state.status === 'ready' && tab === 'sent' ? <SentList items={sent} /> : null}
        </div>
      </div>
    </>
  )
}
