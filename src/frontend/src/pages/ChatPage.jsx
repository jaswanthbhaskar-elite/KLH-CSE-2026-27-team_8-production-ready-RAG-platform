import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useLocation, useNavigate, useOutletContext, useParams } from 'react-router-dom'

import { queryApi } from '../api/index.js'
import { useToast } from '../context/ToastContext.jsx'
import { conversationsApi } from '../api/index.js'
import Skeleton from '../components/common/Skeleton.jsx'
import { historyErrorText } from '../utils/history.js'
import { ApiError } from '../api/errors.js'
import Composer from '../components/chat/Composer.jsx'
import EmptyChat from '../components/chat/EmptyChat.jsx'
import Message from '../components/chat/Message.jsx'
import SourcePanel from '../components/chat/SourcePanel.jsx'
import EmptyState from '../components/common/EmptyState.jsx'
import Button from '../components/common/Button.jsx'
import { Plus } from 'lucide-react'
import TopBar from '../components/layout/TopBar.jsx'
import { allowedPurposes, allowedScopes } from '../config/roles.js'
import { useConversations } from '../context/ConversationsContext.jsx'
import { useAuth } from '../context/AuthContext.jsx'
import { useAnswerActions } from '../hooks/useAnswerActions.js'
import { saveableTraceIds } from '../utils/answers.js'
import { plural } from '../utils/format.js'
import {
  appendMessages,
  createPendingAssistantMessage,
  createUserMessage,
  patchMessage,
} from '../utils/conversations.js'

export default function ChatPage() {
  const { conversationId } = useParams()
  const navigate = useNavigate()
  const location = useLocation()
  const handoff = useRef(false)
  const creating = useRef(false)
  const { openNav } = useOutletContext()
  const { role } = useAuth()
  const { add, update, open, reload, conversations } = useConversations()
  const toast = useToast()

  const conversation = conversationId ? conversations.find((item) => item.id === conversationId) ?? null : null

  const [load, setLoad] = useState({ id: null, status: 'idle', error: null })
  const [attempt, setAttempt] = useState(0)
  const [draft, setDraft] = useState('')
  const [purpose, setPurpose] = useState(() => allowedPurposes(role)[0])
  const [scopes, setScopes] = useState(() => allowedScopes(role))
  const [panel, setPanel] = useState(null) // { messageId, key }
  const [focusToken, setFocusToken] = useState(0)
  const answerActions = useAnswerActions()
  const controllers = useRef(new Map())
  const scroller = useRef(null)

  const messages = conversation?.messages ?? []
  const busy = messages.some((message) => message.role === 'assistant' && message.state === 'pending')

  // Reopen a saved conversation: its messages come from the server the first time it is opened in this page load.
  const loaded = conversation?.loaded === true
  useEffect(() => {
    if (!conversationId || loaded) return undefined
    let cancelled = false
    setLoad({ id: conversationId, status: 'loading', error: null })
    open(conversationId).then(
      () => !cancelled && setLoad({ id: conversationId, status: 'ready', error: null }),
      (failure) => !cancelled && setLoad({ id: conversationId, status: failure?.status === 404 ? 'missing' : 'error', error: failure }),
    )
    return () => {
      cancelled = true
    }
  }, [conversationId, loaded, attempt, open])

  // Close the source panel when moving to another conversation.
  useEffect(() => {
    setPanel(null)
    setFocusToken((value) => value + 1)
  }, [conversationId])

  // Load saved/rating state for the answers on screen (only the signed-in account's own are ever reported).
  const traceKey = saveableTraceIds(conversation).join(',')
  useEffect(() => {
    if (traceKey) answerActions.refresh(traceKey.split(','))
  }, [traceKey, answerActions.refresh])

  // Keep the newest message in view.
  useEffect(() => {
    const node = scroller.current
    if (node) node.scrollTo({ top: node.scrollHeight, behavior: 'smooth' })
  }, [messages.length, busy])

  const run = useCallback(
    async (convId, assistantId, request) => {
      const controller = new AbortController()
      controllers.current.set(assistantId, controller)
      try {
        const response = await queryApi.ask({ ...request, conversationId: convId, signal: controller.signal })
        update(convId, (item) => patchMessage(item, assistantId, { state: 'done', response, error: undefined }))
      } catch (error) {
        const aborted = error instanceof ApiError && error.kind === 'aborted'
        update(convId, (item) =>
          patchMessage(item, assistantId, {
            state: aborted ? 'cancelled' : 'error',
            error: { kind: error?.kind ?? 'unexpected', message: error?.message ?? 'Something went wrong.', traceId: error?.traceId ?? null },
          }),
        )
      } finally {
        controllers.current.delete(assistantId)
        reload({ quiet: true }) // the server has saved the turn: bring titles and order up to date
      }
    },
    [update, reload],
  )

  async function send(override) {
    const question = (override?.question ?? draft).trim()
    const askPurpose = override?.purpose ?? purpose
    const askScopes = override?.scopes ?? scopes
    if (creating.current) return
    let base = conversation
    if (!base) {
      creating.current = true
      try {
        base = add(await conversationsApi.create())
      } catch (failure) {
        toast.error(historyErrorText(failure, 'The chat could not be started. Your question is still in the box.'))
        return
      } finally {
        creating.current = false
      }
    }
    const userMessage = createUserMessage({ content: question, purpose: askPurpose, scopes: askScopes })
    const assistant = createPendingAssistantMessage()
    update(base.id, (item) => appendMessages(item, [userMessage, assistant]))
    setDraft('')
    if (!conversation) navigate(`/c/${base.id}`, { replace: true })
    run(base.id, assistant.id, { question, purpose: askPurpose, scopes: askScopes })
  }

  // Home hands over a question (or just a collection) through navigation state. The server still checks every request.
  useEffect(() => {
    const state = location.state
    if (handoff.current || conversationId || !state) return
    const permitted = allowedScopes(role)
    if (state.ask) {
      handoff.current = true
      const askPurpose = allowedPurposes(role).includes(state.ask.purpose) ? state.ask.purpose : allowedPurposes(role)[0]
      const askScopes = (state.ask.scopes ?? []).filter((id) => permitted.includes(id))
      setPurpose(askPurpose)
      setScopes(askScopes)
      if (askScopes.length > 0 && String(state.ask.question ?? '').trim().length >= 3) {
        send({ question: state.ask.question, purpose: askPurpose, scopes: askScopes })
      } else {
        setDraft(String(state.ask.question ?? ''))
      }
    } else if (Array.isArray(state.scopes)) {
      handoff.current = true
      const chosen = state.scopes.filter((id) => permitted.includes(id))
      if (chosen.length > 0) setScopes(chosen)
      setFocusToken((value) => value + 1)
    }
    // Runs once on arrival; `send` is intentionally read at that moment.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  function stop(assistantId) {
    controllers.current.get(assistantId)?.abort()
  }

  function stopCurrent() {
    const pending = messages.find((message) => message.role === 'assistant' && message.state === 'pending')
    if (pending) stop(pending.id)
  }

  function retry(assistantId) {
    if (!conversation) return
    const index = conversation.messages.findIndex((message) => message.id === assistantId)
    const asked = conversation.messages[index - 1]
    if (!asked || asked.role !== 'user') return
    update(conversation.id, (item) => patchMessage(item, assistantId, { state: 'pending', response: undefined, error: undefined }))
    run(conversation.id, assistantId, { question: asked.content, purpose: asked.purpose, scopes: asked.scopes })
  }

  const panelSources = useMemo(() => {
    if (!panel) return null
    const message = messages.find((item) => item.id === panel.messageId)
    return message?.response?.citations ?? null
  }, [panel, messages])

  useEffect(() => {
    if (panel && !panelSources) setPanel(null)
  }, [panel, panelSources])

  if (conversationId && !loaded) {
    const status = load.id === conversationId ? load.status : 'loading'
    if (status === 'loading' || status === 'idle') {
      return (
        <>
          <TopBar onMenu={openNav} title="Opening chat" />
          <div className="chat__empty-wrap" role="status" aria-label="Loading chat">
            <div className="chat__loading"><Skeleton height={28} /><Skeleton height={90} /><Skeleton height={28} /><Skeleton height={120} /></div>
          </div>
        </>
      )
    }
    const missing = status === 'missing'
    return (
      <>
        <TopBar onMenu={openNav} title={missing ? 'Chat not found' : 'Chat could not be opened'} />
        <div className="chat__empty-wrap">
          <EmptyState
            title={missing ? 'This chat is not available' : 'This chat could not be opened'}
            actions={
              <>
                {missing ? null : <Button onClick={() => setAttempt((value) => value + 1)}>Try again</Button>}
                <Button variant="primary" onClick={() => navigate('/chat')}>Start a new chat</Button>
              </>
            }
          >
            {missing ? 'It was deleted, or it does not belong to your account.' : historyErrorText(load.error, 'Check your connection and try again.')}
          </EmptyState>
        </div>
      </>
    )
  }

  const composer = (
    <Composer
      role={role}
      value={draft}
      onChange={setDraft}
      onSubmit={() => send()}
      onStop={stopCurrent}
      busy={busy}
      purpose={purpose}
      onPurposeChange={setPurpose}
      scopes={scopes}
      onScopesChange={setScopes}
      focusToken={focusToken}
      idPrefix={messages.length === 0 ? 'chat-stage' : 'chat'}
    />
  )
  let turn = 0

  return (
    <div className={`chat ${panelSources ? 'chat--panel' : ''} ${messages.length === 0 ? 'chat--stage' : 'chat--thread'}`}>
      <div className="chat__main">
        <TopBar onMenu={openNav} title={conversation?.title ?? 'New chat'} subtitle={conversation ? `${plural(messages.filter((m) => m.role === 'user').length, 'question')} in this chat` : 'Ask about the documents your role can search'}>
          {conversation ? (
            <Button size="sm" icon={Plus} onClick={() => navigate('/chat')}>New chat</Button>
          ) : null}
        </TopBar>
        <div className="chat__scroll" ref={scroller}>
          <div className="chat__column">
            {messages.length === 0 ? (
              <EmptyChat role={role} onPick={(text) => { setDraft(text); setFocusToken((value) => value + 1) }}>
                {composer}
              </EmptyChat>
            ) : (
              <div className="thread" aria-live="polite">
                {messages.map((message) => {
                  if (message.role === 'user') turn += 1
                  return (
                    <Message
                      key={message.id}
                      message={message}
                      turn={message.role === 'user' ? turn : undefined}
                      onOpenSources={(messageId, key) => setPanel({ messageId, key })}
                      onRetry={retry}
                      onStop={stop}
                      answerActions={answerActions}
                      activeKey={panel?.messageId === message.id ? panel.key : null}
                      panelOpen={panel?.messageId === message.id}
                    />
                  )
                })}
              </div>
            )}
          </div>
        </div>
        {messages.length > 0 ? (
          <div className="chat__composer chat__dock">
            <div className="chat__column">
              {composer}
              <p className="chat__disclaimer">Answers are checked against the retrieved passages, but they can still be wrong. Open the sources to confirm.</p>
            </div>
          </div>
        ) : null}
      </div>
      {panelSources ? <SourcePanel sources={panelSources} focusKey={panel.key} onClose={() => setPanel(null)} /> : null}
    </div>
  )
}
