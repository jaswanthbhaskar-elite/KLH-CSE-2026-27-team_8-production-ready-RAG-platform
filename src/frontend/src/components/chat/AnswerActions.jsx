import { Bookmark, BookmarkCheck, Check, Copy, ThumbsDown, ThumbsUp } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { COMMENT_LIMIT, feedbackLabel } from '../../utils/answers.js'
import Button from '../common/Button.jsx'

function CopyAnswer({ text }) {
  const [copied, setCopied] = useState(false)
  const timer = useRef(null)
  useEffect(() => () => clearTimeout(timer.current), [])

  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      clearTimeout(timer.current)
      timer.current = setTimeout(() => setCopied(false), 1600)
    } catch {
      setCopied(false)
    }
  }

  const Icon = copied ? Check : Copy
  return (
    <button type="button" className="act" onClick={copy} aria-label="Copy answer">
      <Icon size={15} aria-hidden="true" />
      <span>{copied ? 'Copied' : 'Copy'}</span>
    </button>
  )
}

/** Why-box that opens after a thumbs-down (and can be opened after a thumbs-up). */
export function FeedbackForm({ initial = '', busy, onSubmit, onCancel }) {
  const [text, setText] = useState(initial)
  return (
    <form
      className="feedback-form"
      onSubmit={(event) => {
        event.preventDefault()
        onSubmit(text)
      }}
    >
      <label className="feedback-form__label" htmlFor="feedback-text">
        What went wrong? <span className="feedback-form__opt">Optional</span>
      </label>
      <textarea
        id="feedback-text"
        className="feedback-form__text"
        value={text}
        maxLength={COMMENT_LIMIT}
        rows={3}
        onChange={(event) => setText(event.target.value)}
        placeholder="For example: it missed an exception, or quoted the wrong rule."
      />
      <div className="feedback-form__foot">
        <span className="feedback-form__note">Administrators can read this note. Your name is not attached.</span>
        <span className="feedback-form__count">{text.length}/{COMMENT_LIMIT}</span>
      </div>
      <div className="feedback-form__actions">
        <Button size="sm" variant="primary" type="submit" disabled={busy}>
          Send
        </Button>
        <Button size="sm" variant="ghost" onClick={onCancel}>
          Not now
        </Button>
      </div>
    </form>
  )
}

/**
 * Copy, save and rate one answer. Only shown for answered responses (see utils/answers.js isSaveable).
 * `state` is { saved, rating, comment, busy }; the page owns it (hooks/useAnswerActions.js).
 */
export default function AnswerActions({ answer, state, onToggleSave, onRate }) {
  const [asking, setAsking] = useState(false)

  async function choose(rating) {
    const set = await onRate(rating)
    setAsking(set && rating === 'down')
  }

  return (
    <div className="answer-actions">
      <div className="answer-actions__row" role="group" aria-label="Answer actions">
        <CopyAnswer text={answer} />
        <button
          type="button"
          className={`act ${state.saved ? 'act--on' : ''}`}
          aria-pressed={state.saved}
          disabled={state.busy}
          onClick={onToggleSave}
        >
          {state.saved ? <BookmarkCheck size={15} aria-hidden="true" /> : <Bookmark size={15} aria-hidden="true" />}
          <span>{state.saved ? 'Saved' : 'Save'}</span>
        </button>
        <span className="answer-actions__sep" aria-hidden="true" />
        <button
          type="button"
          className={`act act--icon ${state.rating === 'up' ? 'act--up' : ''}`}
          aria-pressed={state.rating === 'up'}
          aria-label="Helpful"
          title="Helpful"
          disabled={state.busy}
          onClick={() => choose('up')}
        >
          <ThumbsUp size={15} aria-hidden="true" />
        </button>
        <button
          type="button"
          className={`act act--icon ${state.rating === 'down' ? 'act--down' : ''}`}
          aria-pressed={state.rating === 'down'}
          aria-label="Not helpful"
          title="Not helpful"
          disabled={state.busy}
          onClick={() => choose('down')}
        >
          <ThumbsDown size={15} aria-hidden="true" />
        </button>
        {state.rating ? <span className="answer-actions__rated">{feedbackLabel(state.rating)}</span> : null}
        {state.rating && !asking ? (
          <button type="button" className="answer-actions__link" onClick={() => setAsking(true)}>
            {state.comment ? 'Edit note' : 'Add a note'}
          </button>
        ) : null}
      </div>
      {asking && state.rating ? (
        <FeedbackForm
          initial={state.comment ?? ''}
          busy={state.busy}
          onCancel={() => setAsking(false)}
          onSubmit={async (text) => {
            await onRate(state.rating, text)
            setAsking(false)
          }}
        />
      ) : null}
    </div>
  )
}
