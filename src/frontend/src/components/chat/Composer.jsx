import { ArrowUp, Sparkles, Square } from 'lucide-react'
import { useEffect, useLayoutEffect, useRef } from 'react'

import { allowedPurposes, purposeLabel } from '../../config/roles.js'
import ScopePicker from './ScopePicker.jsx'

export const MIN_QUESTION = 3
export const MAX_QUESTION = 1000

export function validateQuestion(text, scopes) {
  const trimmed = text.trim()
  if (trimmed.length < MIN_QUESTION) return { ok: false, reason: `Type at least ${MIN_QUESTION} characters.` }
  if (trimmed.length > MAX_QUESTION) return { ok: false, reason: `Questions can be up to ${MAX_QUESTION} characters.` }
  if (scopes.length === 0) return { ok: false, reason: 'Choose at least one collection to search.' }
  return { ok: true, reason: null }
}

export default function Composer({ role, value, onChange, onSubmit, onStop, busy, purpose, onPurposeChange, scopes, onScopesChange, focusToken, placeholder = 'Ask about documents you can access', idPrefix = 'chat' }) {
  const textarea = useRef(null)
  const check = validateQuestion(value, scopes)
  const length = value.trim().length
  const nearLimit = length > MAX_QUESTION * 0.8

  useLayoutEffect(() => {
    const node = textarea.current
    if (!node) return
    node.style.height = 'auto'
    node.style.height = `${Math.min(node.scrollHeight, 200)}px`
  }, [value])

  useEffect(() => {
    textarea.current?.focus()
  }, [focusToken])

  function onKeyDown(event) {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      if (check.ok && !busy) onSubmit()
    }
  }

  return (
    <form
      className="composer"
      onSubmit={(event) => {
        event.preventDefault()
        if (check.ok && !busy) onSubmit()
      }}
    >
      <label htmlFor={`${idPrefix}-question`} className="sr-only">
        Your question
      </label>
      <div className="composer__field">
      <span className="composer__glyph" aria-hidden="true"><Sparkles size={18} /></span>
      <textarea
        id={`${idPrefix}-question`}
        ref={textarea}
        className="composer__input"
        rows={1}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={onKeyDown}
        placeholder={placeholder}
        maxLength={MAX_QUESTION + 200}
        aria-describedby={`${idPrefix}-help`}
      />
      </div>

      <div className="composer__bar">
        <div className="composer__controls">
          <label className="sr-only" htmlFor={`${idPrefix}-purpose`}>
            Purpose
          </label>
          <select id={`${idPrefix}-purpose`} className="select select--compact" value={purpose} onChange={(event) => onPurposeChange(event.target.value)}>
            {allowedPurposes(role).map((id) => (
              <option key={id} value={id}>
                {purposeLabel(id)} purpose
              </option>
            ))}
          </select>
          <ScopePicker role={role} value={scopes} onChange={onScopesChange} />
        </div>

        <div className="composer__end">
          {nearLimit ? (
            <span className={`composer__count ${length > MAX_QUESTION ? 'composer__count--over' : ''}`}>
              {length}/{MAX_QUESTION}
            </span>
          ) : null}
          {busy ? (
            <button type="button" className="send send--stop" onClick={onStop} aria-label="Stop searching" title="Stop">
              <Square size={13} fill="currentColor" aria-hidden="true" />
            </button>
          ) : (
            <button type="submit" className="send" disabled={!check.ok} aria-label="Send question" title={check.ok ? 'Send' : check.reason}>
              <ArrowUp size={17} aria-hidden="true" />
            </button>
          )}
        </div>
      </div>

      <p className="composer__help" id={`${idPrefix}-help`}>
        {check.ok || length === 0 ? 'Enter to send, Shift+Enter for a new line.' : check.reason}
      </p>
    </form>
  )
}
