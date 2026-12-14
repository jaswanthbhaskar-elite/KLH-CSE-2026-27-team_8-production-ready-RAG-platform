import { Search } from 'lucide-react'
import { useState } from 'react'

import { SCOPES } from '../../config/roles.js'
import { FOCUS_OPTIONS } from '../../utils/investigation.js'
import Banner from '../common/Banner.jsx'
import Button from '../common/Button.jsx'

export const MIN_FOLLOW_UP = 10

/**
 * Continue an investigation. Nothing here carries evidence: the server searches again and finds the passages.
 * `finding` is the finding the person asked about (or null). Collections other than the original ones widen the search.
 */
export default function FollowUpPanel({ findings, originalScopes, finding, onFinding, onRun, running, error, limitReached = false }) {
  const [question, setQuestion] = useState('')
  const [scopes, setScopes] = useState(originalScopes)
  const [focus, setFocus] = useState('')
  const toggle = (id) => setScopes((list) => (list.includes(id) ? list.filter((s) => s !== id) : [...list, id]))
  const typed = question.trim().length >= MIN_FOLLOW_UP
  const valid = scopes.length > 0 && (typed || Boolean(finding)) && (!focus || Boolean(finding))
  const widened = scopes.some((s) => !originalScopes.includes(s))
  if (limitReached) return <Banner tone="info">This investigation has reached its follow-up limit. Start a new investigation to keep going.</Banner>
  return (
    <form className="inv-form inv-followup" aria-label="Follow-up investigation" onSubmit={(event) => { event.preventDefault(); if (valid && !running) onRun({ question: question.trim(), scopes, findingId: finding?.finding_id ?? null, focus: focus || null }) }}>
      <p className="inv-where">The original report stays as it is. New evidence is added below it, and any change to a conclusion is shown with the reason.</p>
      <div className="inv-followup__row">
        <label className="inv-field">
          <span>About this finding (optional)</span>
          <select value={finding?.finding_id ?? ''} onChange={(e) => { onFinding(findings.find((f) => f.finding_id === e.target.value) ?? null); if (!e.target.value) setFocus('') }} disabled={running}>
            <option value="">The investigation as a whole</option>
            {findings.map((f) => <option key={f.finding_id} value={f.finding_id}>{f.finding_id} · {f.label}</option>)}
          </select>
        </label>
        <label className="inv-field">
          <span>Look for a missing condition</span>
          <select value={focus} onChange={(e) => setFocus(e.target.value)} disabled={running || !finding}>
            <option value="">{finding ? 'Any' : 'Choose a finding first'}</option>
            {FOCUS_OPTIONS.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
          </select>
        </label>
      </div>
      <fieldset className="inv-form__scopes" disabled={running}>
        <legend>Collections to search{widened ? ' (wider than the original)' : ''}</legend>
        {SCOPES.map((scope) => (
          <label key={scope.id} className={`inv-scope ${scopes.includes(scope.id) ? 'inv-scope--on' : ''}`}>
            <input type="checkbox" checked={scopes.includes(scope.id)} onChange={() => toggle(scope.id)} />
            <span><strong>{scope.label}</strong><small>{originalScopes.includes(scope.id) ? 'In the original search' : 'Adds this collection'}</small></span>
          </label>
        ))}
      </fieldset>
      <label className="inv-form__q">
        <span>Follow-up question{finding ? ' (optional)' : ''}</span>
        <textarea value={question} onChange={(e) => setQuestion(e.target.value)} maxLength={1000} rows={2} disabled={running}
          placeholder="For example: Does the handbook say which programmes the 75 percent rule applies to?" />
      </label>
      {error ? <Banner tone="danger" role="alert">{error}</Banner> : null}
      <div className="inv-form__actions">
        <Button variant="primary" icon={Search} type="submit" disabled={!valid || running}>{running ? 'Searching…' : 'Search for more evidence'}</Button>
        {!valid && !running ? <span className="inv-where">{scopes.length === 0 ? 'Choose at least one collection.' : `Write at least ${MIN_FOLLOW_UP} characters, or choose a finding.`}</span> : null}
      </div>
    </form>
  )
}
