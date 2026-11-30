import { CircleAlert, RefreshCw } from 'lucide-react'

import { purposeLabel, scopeLabel } from '../../config/roles.js'
import Badge from '../common/Badge.jsx'
import Button from '../common/Button.jsx'
import CopyButton from '../common/CopyButton.jsx'
import { LogoMark } from '../common/Logo.jsx'
import SourceList from './SourceList.jsx'
import ThinkingIndicator from './ThinkingIndicator.jsx'

// needs_review reasons that mean "retrieval worked, but no answer could be produced".
const GENERATION_ERRORS = new Set([
  'ollama_unavailable',
  'model_not_found',
  'model_not_configured',
  'generation_timeout',
  'invalid_model_response',
  'uncited_answer',
  'context_budget_exceeded',
  'context_overflow',
])
const RETRYABLE = new Set([
  'ollama_unavailable',
  'generation_timeout',
  'invalid_model_response',
  'model_not_found',
  'uncited_answer',
  'generation_busy',
  'rate_limited',
])

const NEXT_STEP = {
  ollama_unavailable: 'Start Ollama on the server, then try again.',
  model_not_found: 'Ask an administrator to install the configured model, then try again.',
  model_not_configured: 'Ask an administrator to set OLLAMA_MODEL.',
  generation_timeout: 'Try again, or ask a shorter question.',
  context_budget_exceeded: 'Try a shorter question, or ask an administrator to raise OLLAMA_NUM_CTX.',
  context_overflow: 'Ask an administrator to raise RAG_TOKEN_SAFETY_FACTOR or OLLAMA_NUM_CTX.',
}

function describe(response) {
  // Capacity limits come back as HTTP 503 and 429; they are not internal errors.
  if (response.errorCode === 'generation_busy') {
    return { tone: 'warn', label: 'Server busy', title: 'Other questions are being answered. Try again in a few seconds.' }
  }
  if (response.errorCode === 'rate_limited') {
    return { tone: 'warn', label: 'Too many questions', title: 'Wait a moment before asking again.' }
  }
  if (response.httpStatus >= 500) {
    return { tone: 'danger', label: 'Server error', title: 'The backend reported an internal error.' }
  }
  if (response.status === 'answered') {
    return { tone: 'success', label: 'Answered', title: response.model ? `Written by ${response.model} from the cited passages.` : 'Written from the cited passages.' }
  }
  if (response.status === 'refused') {
    if (response.errorCode === 'insufficient_context') {
      return { tone: 'warn', label: 'Not enough information', title: 'The retrieved passages do not contain the answer.' }
    }
    return { tone: 'danger', label: 'Refused', title: 'The request was not allowed.' }
  }
  if (GENERATION_ERRORS.has(response.errorCode)) {
    return { tone: 'danger', label: 'Answer unavailable', title: 'Sources were found, but no answer was produced.' }
  }
  return { tone: 'warn', label: 'Needs review', title: 'No answer was produced. See the reason below.' }
}

function UserMessage({ message }) {
  return (
    <div className="msg msg--user">
      <div className="msg__bubble">{message.content}</div>
      <div className="msg__chips" aria-label="Request settings">
        <span className="chip">{purposeLabel(message.purpose)}</span>
        {message.scopes.map((scope) => (
          <span key={scope} className="chip">
            {scopeLabel(scope)}
          </span>
        ))}
      </div>
    </div>
  )
}

function ResponseBody({ message, onOpenSources, onRetry, activeKey, panelOpen }) {
  const { response } = message
  const badge = describe(response)
  const answered = response.status === 'answered'
  const retryable = response.httpStatus >= 500 || RETRYABLE.has(response.errorCode)

  return (
    <>
      <div className="msg__status">
        <Badge tone={badge.tone} title={badge.title}>
          {badge.label}
        </Badge>
      </div>

      {answered && response.answer ? <p className="msg__text msg__text--answer">{response.answer}</p> : null}
      {response.reason ? <p className="msg__text">{response.reason}</p> : null}
      {NEXT_STEP[response.errorCode] ? <p className="msg__hint">{NEXT_STEP[response.errorCode]}</p> : null}

      {response.citations.length > 0 ? (
        <SourceList
          sources={response.citations}
          label={answered ? 'cited source' : 'retrieved passage'}
          caption={answered ? null : 'These passages were found, but they were not used to write an answer.'}
          onOpen={(key) => onOpenSources(message.id, key)}
          activeKey={activeKey}
          panelOpen={panelOpen}
        />
      ) : null}

      {retryable ? (
        <div className="msg__actions">
          <Button size="sm" icon={RefreshCw} onClick={() => onRetry(message.id)}>
            Try again
          </Button>
        </div>
      ) : null}

      <footer className="msg__foot">
        {response.traceId ? (
          <CopyButton value={response.traceId} label={`trace ${response.traceId.slice(0, 8)}`} title="Copy trace ID" />
        ) : null}
        {answered && response.model ? <span className="msg__model mono">{response.model}</span> : null}
      </footer>
    </>
  )
}

function ErrorBody({ message, onRetry }) {
  const { error } = message
  return (
    <div className="msg__error" role="alert">
      <CircleAlert size={16} aria-hidden="true" />
      <div>
        <p>{message.state === 'cancelled' ? 'Request cancelled.' : error.message}</p>
        {error.traceId ? <CopyButton value={error.traceId} label={`trace ${error.traceId.slice(0, 8)}`} title="Copy trace ID" /> : null}
        <div className="msg__actions">
          <Button size="sm" icon={RefreshCw} onClick={() => onRetry(message.id)}>
            Try again
          </Button>
        </div>
      </div>
    </div>
  )
}

function AssistantMessage({ message, onOpenSources, onRetry, onStop, activeKey, panelOpen }) {
  return (
    <div className="msg msg--assistant">
      <span className="msg__avatar">
        <LogoMark size={26} />
      </span>
      <div className="msg__body">
        {message.state === 'pending' ? <ThinkingIndicator onStop={() => onStop(message.id)} /> : null}
        {message.state === 'done' ? (
          <ResponseBody message={message} onOpenSources={onOpenSources} onRetry={onRetry} activeKey={activeKey} panelOpen={panelOpen} />
        ) : null}
        {message.state === 'error' || message.state === 'cancelled' ? <ErrorBody message={message} onRetry={onRetry} /> : null}
      </div>
    </div>
  )
}

export default function Message({ message, ...rest }) {
  return message.role === 'user' ? <UserMessage message={message} /> : <AssistantMessage message={message} {...rest} />
}
