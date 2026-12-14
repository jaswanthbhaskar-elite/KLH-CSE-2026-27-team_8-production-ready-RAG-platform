import { Bookmark, Play, Plus } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate, useOutletContext, useParams } from 'react-router-dom'

import { investigationsApi } from '../api/index.js'
import Banner from '../components/common/Banner.jsx'
import Button from '../components/common/Button.jsx'
import EmptyState from '../components/common/EmptyState.jsx'
import { ConfirmDialog } from '../components/common/Modal.jsx'
import Skeleton from '../components/common/Skeleton.jsx'
import FollowUpPanel from '../components/investigations/FollowUpPanel.jsx'
import InvestigationHistory from '../components/investigations/InvestigationHistory.jsx'
import ReportView from '../components/investigations/ReportView.jsx'
import SavedReports from '../components/investigations/SavedReports.jsx'
import TopBar from '../components/layout/TopBar.jsx'
import { SCOPES } from '../config/roles.js'
import { MODE_TEXT } from '../utils/investigation.js'
import { useToast } from '../context/ToastContext.jsx'

export const MIN_QUESTION = 10

/** The form: choose collections, write the question. Pure, so it can be tested in every state. */
export function InvestigationForm({ scopes, onScopes, question, onQuestion, onRun, running, error, mode = 'fast', onMode = null }) {
  const valid = scopes.length > 0 && question.trim().length >= MIN_QUESTION
  const toggle = (id) => onScopes(scopes.includes(id) ? scopes.filter((s) => s !== id) : [...scopes, id])
  return (
    <form className="inv-form" onSubmit={(event) => { event.preventDefault(); if (valid && !running) onRun() }}>
      <fieldset className="inv-form__scopes" disabled={running}>
        <legend>Collections to compare</legend>
        {SCOPES.map((scope) => (
          <label key={scope.id} className={`inv-scope ${scopes.includes(scope.id) ? 'inv-scope--on' : ''}`}>
            <input type="checkbox" checked={scopes.includes(scope.id)} onChange={() => toggle(scope.id)} />
            <span><strong>{scope.label}</strong><small>{scope.hint}</small></span>
          </label>
        ))}
      </fieldset>
      {onMode ? (
        <fieldset className="inv-form__mode" disabled={running}>
          <legend>How much to read</legend>
          {['fast', 'comprehensive'].map((id) => (
            <label key={id} className={`inv-scope ${mode === id ? 'inv-scope--on' : ''}`}>
              <input type="radio" name="inv-mode" value={id} checked={mode === id} onChange={() => onMode(id)} />
              <span><strong>{id === 'fast' ? 'Fast' : 'Comprehensive'}</strong><small>{MODE_TEXT[id].split(': ')[1]}</small></span>
            </label>
          ))}
        </fieldset>
      ) : null}
      <label className="inv-form__q">
        <span>Investigation question</span>
        <textarea value={question} onChange={(event) => onQuestion(event.target.value)} maxLength={1000} rows={3} disabled={running}
          placeholder="For example: Do the attendance rules in the regulations and the course handbooks agree?" />
      </label>
      {error ? <Banner tone="danger" role="alert">{error}</Banner> : null}
      <div className="inv-form__actions">
        <Button variant="primary" icon={Play} type="submit" disabled={!valid || running}>{running ? 'Investigating…' : 'Run investigation'}</Button>
        {!valid && !running ? <span className="inv-where">{scopes.length === 0 ? 'Choose at least one collection.' : `Write at least ${MIN_QUESTION} characters.`}</span> : null}
      </div>
    </form>
  )
}

export default function InvestigationsPage() {
  const { investigationId } = useParams()
  const { openNav } = useOutletContext()
  const navigate = useNavigate()
  const toast = useToast()
  const [mode, setMode] = useState('fast')
  const [scopes, setScopes] = useState(() => SCOPES.slice(0, 2).map((s) => s.id))
  const [question, setQuestion] = useState('')
  const [running, setRunning] = useState(false)
  const [runError, setRunError] = useState(null)
  const [current, setCurrent] = useState(null) // { status: 'loading'|'ready'|'error'|'missing', item, error }
  const [list, setList] = useState({ status: 'loading', items: [], error: null })
  const [following, setFollowing] = useState(false)
  const [followError, setFollowError] = useState(null)
  const [askAbout, setAskAbout] = useState(null)
  const [saving, setSaving] = useState(false)
  const [pendingDelete, setPendingDelete] = useState(null)
  const [deleting, setDeleting] = useState(false)
  const controller = useRef(null)

  const loadList = useCallback(async () => {
    setList((state) => ({ ...state, status: state.items.length ? 'ready' : 'loading' }))
    try {
      const { items } = await investigationsApi.list()
      setList({ status: 'ready', items, error: null })
    } catch (error) {
      setList({ status: 'error', items: [], error: error?.message || 'Saved reports could not be loaded.' })
    }
  }, [])

  useEffect(() => { loadList() }, [loadList])
  useEffect(() => () => controller.current?.abort(), [])

  // Reopen a saved report from its address.
  useEffect(() => {
    if (!investigationId) return undefined
    let cancelled = false
    setCurrent({ status: 'loading' })
    investigationsApi.get({ id: investigationId }).then(
      (item) => !cancelled && setCurrent({ status: 'ready', item }),
      (error) => !cancelled && setCurrent({ status: error?.status === 404 ? 'missing' : 'error', error }),
    )
    return () => { cancelled = true }
  }, [investigationId])

  async function run() {
    controller.current?.abort()
    controller.current = new AbortController()
    setRunning(true)
    setRunError(null)
    setCurrent(null)
    try {
      const item = await investigationsApi.run({ question: question.trim(), scopes, mode, signal: controller.current.signal })
      if (investigationId) navigate('/investigations', { replace: true })
      setCurrent({ status: 'ready', item })
    } catch (error) {
      if (error?.kind !== 'aborted') setRunError(error?.message || 'The investigation could not be completed.')
    } finally {
      setRunning(false)
    }
  }

  async function followUp(request) {
    controller.current?.abort()
    controller.current = new AbortController()
    setFollowing(true)
    setFollowError(null)
    try {
      const { item: updated } = await investigationsApi.followUp({ id: current.item.id, ...request, signal: controller.current.signal })
      setCurrent({ status: 'ready', item: updated })
      setAskAbout(null)
      toast.success('Follow-up added to the history.')
      loadList()
    } catch (error) {
      if (error?.kind !== 'aborted') setFollowError(error?.message || 'The follow-up could not be completed.')
    } finally {
      setFollowing(false)
    }
  }

  async function save() {
    setSaving(true)
    try {
      const saved = await investigationsApi.save({ id: current.item.id })
      setCurrent((state) => ({ ...state, item: { ...state.item, saved: true, title: saved.title } }))
      toast.success('Report saved.')
      loadList()
    } catch (error) {
      toast.error(error?.message || 'The report could not be saved.')
    } finally {
      setSaving(false)
    }
  }

  async function confirmDelete() {
    setDeleting(true)
    try {
      await investigationsApi.remove({ id: pendingDelete.id })
      if (current?.item?.id === pendingDelete.id) {
        setCurrent(null)
        if (investigationId) navigate('/investigations', { replace: true })
      }
      toast.success('Report deleted.')
      setPendingDelete(null)
      loadList()
    } catch (error) {
      toast.error(error?.message || 'The report could not be deleted.')
    } finally {
      setDeleting(false)
    }
  }

  const item = current?.status === 'ready' ? current.item : null
  const listState = list.status === 'loading' ? 'loading' : list.status === 'error' ? 'error' : list.items.length === 0 ? 'empty' : 'list'

  return (
    <>
      <TopBar onMenu={openNav} title="Investigations" subtitle="Compare evidence across collections">
        {investigationId || item ? <Button size="sm" icon={Plus} onClick={() => { setCurrent(null); navigate('/investigations') }}>New investigation</Button> : null}
      </TopBar>
      <div className="page">
        <div className="inv">
          <div className="inv__main">
            {!item && current?.status !== 'loading' && current?.status !== 'missing' && current?.status !== 'error' ? (
              <>
                <p className="page__lead">Ask a question that spans several collections. The platform reads the most relevant passages, extracts quoted claims, and proposes where they agree, conflict or may be out of date. Every finding is a lead for a person to check.</p>
                <InvestigationForm scopes={scopes} onScopes={setScopes} question={question} onQuestion={setQuestion} onRun={run} running={running} error={runError} mode={mode} onMode={setMode} />
              </>
            ) : null}
            {running ? (
              <div role="status" aria-label="Investigation running" className="inv-running">
                <p>Reading passages and comparing claims with the local model. This can take a few minutes.</p>
                <Skeleton height={20} /><Skeleton height={80} /><Skeleton height={20} />
              </div>
            ) : null}
            {current?.status === 'loading' ? <div role="status" aria-label="Loading report"><Skeleton height={20} /><Skeleton height={120} /></div> : null}
            {current?.status === 'missing' ? (
              <EmptyState title="This report is not available" actions={<Button variant="primary" onClick={() => navigate('/investigations')}>Start an investigation</Button>}>
                It was deleted, or it does not belong to your account.
              </EmptyState>
            ) : null}
            {current?.status === 'error' ? (
              <EmptyState title="This report could not be opened" actions={<Button onClick={() => navigate(0)}>Try again</Button>}>{current.error?.message || 'Check your connection and try again.'}</EmptyState>
            ) : null}
            {item ? (
              <>
                <header className="inv-head">
                  <div>
                    <h2 className="inv-title">{item.title}</h2>
                    <p className="inv-where">{item.report.question}</p>
                  </div>
                  <div className="inv-head__actions">
                    {item.saved ? <span className="inv-saved-tag"><Bookmark size={14} aria-hidden="true" /> Saved</span> : <Button variant="primary" icon={Bookmark} onClick={save} disabled={saving}>{saving ? 'Saving…' : 'Save report'}</Button>}
                    <Button onClick={() => setPendingDelete(item)}>Delete</Button>
                  </div>
                </header>
                {!item.saved ? <Banner tone="info">This report is a draft. It is kept for a day unless you save it.</Banner> : null}
                <ReportView report={item.view} onAsk={(finding) => { setAskAbout(finding); document.getElementById('inv-followup')?.scrollIntoView?.({ block: 'start' }) }} />
                <section aria-labelledby="inv-history-h" id="inv-history">
                  <h2 className="inv-h" id="inv-history-h">Investigation history and follow-ups</h2>
                  <h3 className="inv-h inv-h--sub" id="inv-followup-h">Ask a follow-up</h3>
                  <div id="inv-followup">
                  <FollowUpPanel key={`${item.id}-${item.rounds.length}`} findings={item.view.findings} originalScopes={item.report.scopes} finding={askAbout} onFinding={setAskAbout}
                    onRun={followUp} running={following} error={followError} limitReached={item.rounds.length >= 10} />
                  {following ? <div role="status" aria-label="Follow-up running" className="inv-running"><p>Searching again and checking new passages with the local model. The original report is not changed.</p><Skeleton height={20} /><Skeleton height={60} /></div> : null}
                  </div>
                  <h3 className="inv-h inv-h--sub">History</h3>
                  <InvestigationHistory report={item.report} rounds={item.rounds} />
                </section>
              </>
            ) : null}
          </div>
          <aside className="inv__side" aria-label="Saved investigations">
            <h2 className="inv-h">Saved reports</h2>
            <SavedReports state={listState} error={list.error} items={list.items} activeId={investigationId} onDelete={setPendingDelete} onRetry={loadList} />
          </aside>
        </div>
      </div>
      {pendingDelete ? (
        <ConfirmDialog title="Delete this report?" confirmLabel="Delete report" busy={deleting} onCancel={() => setPendingDelete(null)} onConfirm={confirmDelete}>
          “{pendingDelete.title}” will be deleted from your account. The documents it cites are not affected. This cannot be undone.
        </ConfirmDialog>
      ) : null}
    </>
  )
}
