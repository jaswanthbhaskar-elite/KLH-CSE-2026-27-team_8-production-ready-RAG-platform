import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useOutletContext, useParams } from 'react-router-dom'

import { queryApi } from '../api/index.js'
import { ApiError } from '../api/errors.js'
import Composer from '../components/chat/Composer.jsx'
import EmptyChat from '../components/chat/EmptyChat.jsx'
import Message from '../components/chat/Message.jsx'
import SourcePanel from '../components/chat/SourcePanel.jsx'
import EmptyState from '../components/common/EmptyState.jsx'
import Button from '../components/common/Button.jsx'
import TopBar from '../components/layout/TopBar.jsx'
import { allowedPurposes, allowedScopes } from '../config/roles.js'
import { useConversations } from '../context/ConversationsContext.jsx'
import { useAuth } from '../context/AuthContext.jsx'
import {
  appendMessages,
  createConversation,
  createPendingAssistantMessage,
  createUserMessage,
  patchMessage,
} from '../utils/conversations.js'

export default function ChatPage() {
  const { conversationId } = useParams()
  const navigate = useNavigate()
  const { openNav } = useOutletContext()
  const { role } = useAuth()
  const { add, update, get, conversations } = useConversations()

  const conversation = conversationId ? conversations.find((item) => item.id === conversationId) ?? null : null

  const [draft, setDraft] = useState('')
  const [purpose, setPurpose] = useState(() => allowedPurposes(role)[0])
  const [scopes, setScopes] = useState(() => allowedScopes(role))
  const [panel, setPanel] = useState(null) // { messageId, key }
  const [focusToken, setFocusToken] = useState(0)
  const controllers = useRef(new Map())
  const scroller = useRef(null)

  const messages = conversation?.messages ?? []
  const busy = messages.some((message) => message.role === 'assistant' && message.state === 'pending')

  // Close the source panel when moving to another conversation.
  useEffect(() => {
    setPanel(null)
    setFocusToken((value) => value + 1)
  }, [conversationId])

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
        const response = await queryApi.ask({ ...request, signal: controller.signal })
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
      }
    },
    [update],
  )

  function send() {
    const question = draft.trim()
    const base = conversation ?? add(createConversation())
    const userMessage = createUserMessage({ content: question, purpose, scopes })
    const assistant = createPendingAssistantMessage()
    update(base.id, (item) => appendMessages(item, [userMessage, assistant]))
    setDraft('')
    if (!conversation) navigate(`/c/${base.id}`, { replace: true })
    run(base.id, assistant.id, { question, purpose, scopes })
  }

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

  if (conversationId && !conversation && !get(conversationId)) {
    return (
      <>
        <TopBar onMenu={openNav} title="Conversation not found" />
        <div className="chat__empty-wrap">
          <EmptyState
            title="This conversation is not available"
            actions={<Button variant="primary" onClick={() => navigate('/')}>Start a new conversation</Button>}
          >
            Conversations live only in the tab where they were created, so this one was closed or cleared.
          </EmptyState>
        </div>
      </>
    )
  }

  return (
    <div className={`chat ${panelSources ? 'chat--panel' : ''}`}>
      <div className="chat__main">
        <TopBar onMenu={openNav} title={conversation?.title ?? 'New conversation'} />
        <div className="chat__scroll" ref={scroller}>
          <div className="chat__column">
            {messages.length === 0 ? (
              <EmptyChat role={role} onPick={(text) => { setDraft(text); setFocusToken((value) => value + 1) }} />
            ) : (
              <div className="thread" aria-live="polite">
                {messages.map((message) => (
                  <Message
                    key={message.id}
                    message={message}
                    onOpenSources={(messageId, key) => setPanel({ messageId, key })}
                    onRetry={retry}
                    onStop={stop}
                    activeKey={panel?.messageId === message.id ? panel.key : null}
                    panelOpen={panel?.messageId === message.id}
                  />
                ))}
              </div>
            )}
          </div>
        </div>
        <div className="chat__composer">
          <div className="chat__column">
            <Composer
              role={role}
              value={draft}
              onChange={setDraft}
              onSubmit={send}
              onStop={stopCurrent}
              busy={busy}
              purpose={purpose}
              onPurposeChange={setPurpose}
              scopes={scopes}
              onScopesChange={setScopes}
              focusToken={focusToken}
            />
            <p className="chat__disclaimer">Prototype. Sources are retrieved passages, and no answer is written yet.</p>
          </div>
        </div>
      </div>
      {panelSources ? <SourcePanel sources={panelSources} focusKey={panel.key} onClose={() => setPanel(null)} /> : null}
    </div>
  )
}
