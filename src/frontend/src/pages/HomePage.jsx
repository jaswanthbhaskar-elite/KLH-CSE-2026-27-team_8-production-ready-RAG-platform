import { RefreshCw } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useOutletContext } from 'react-router-dom'

import { adminApi } from '../api/index.js'
import Composer from '../components/chat/Composer.jsx'
import Button from '../components/common/Button.jsx'
import HomeBody from '../components/home/HomeBody.jsx'
import TopBar from '../components/layout/TopBar.jsx'
import { SCOPES, allowedPurposes, allowedScopes, roleLabel } from '../config/roles.js'
import { useAuth } from '../context/AuthContext.jsx'
import { useConversations } from '../context/ConversationsContext.jsx'
import { useDocuments } from '../hooks/useDocuments.js'
import { useSavedAnswers } from '../hooks/useSavedAnswers.js'
import { formatPercent, formatSince } from '../utils/analytics.js'
import { collectionCounts, firstName, greeting, recentActivity, sessionStats } from '../utils/home.js'
import { plural } from '../utils/format.js'

/** Total platform questions for administrators (aggregates only, from the analytics endpoint). */
function useQueryTotals() {
  const [state, setState] = useState({ status: 'loading', data: null })
  useEffect(() => {
    const controller = new AbortController()
    adminApi
      .analytics({ section: 'queries', signal: controller.signal })
      .then((data) => !controller.signal.aborted && setState({ status: 'ready', data }))
      .catch(() => !controller.signal.aborted && setState({ status: 'error', data: null }))
    return () => controller.abort()
  }, [])
  return state
}

function HomeView({ admin, documents, queries }) {
  const { user, role } = useAuth()
  const { openNav } = useOutletContext()
  const navigate = useNavigate()
  const { conversations, status: conversationsStatus } = useConversations()
  const saved = useSavedAnswers()

  const [draft, setDraft] = useState('')
  const [purpose, setPurpose] = useState(() => allowedPurposes(role)[0])
  const [scopes, setScopes] = useState(() => allowedScopes(role))

  const collections = SCOPES.filter((scope) => allowedScopes(role).includes(scope.id))
  const counts = admin && documents?.status === 'ready' ? collectionCounts(documents.documents) : null
  const session = sessionStats(conversations)

  const tiles = useMemo(() => {
    const list = []
    if (saved.status !== 'error') list.push({ label: 'Saved answers', value: saved.status === 'ready' ? saved.items.length : null, hint: 'Kept in your account' })
    list.push({ label: 'Chats', value: conversationsStatus === 'ready' ? session.chats : null, hint: plural(session.questions, 'question') + ' asked' })
    if (admin && documents?.status === 'ready') list.push({ label: 'Documents', value: documents.documents.length, hint: 'In the library' })
    if (admin && queries?.status === 'ready') {
      const q = queries.data
      const since = q.collection_started_at ? `Since ${formatSince(q.collection_started_at)}` : null
      list.push({ label: 'Platform questions', value: q.total_queries, hint: [q.total_queries ? `${formatPercent(q.answered / q.total_queries)} answered` : null, since].filter(Boolean).join(' · ') || null })
    }
    return list
  }, [saved.status, saved.items, session.chats, session.questions, conversationsStatus, admin, documents, queries])

  const activity = recentActivity(conversations, saved.status === 'ready' ? saved.items : [], 5)
  const summary = `${roleLabel(role)} access to ${plural(collections.length, 'collection')}. Every question is checked against your role before any document is searched.`

  function ask() {
    navigate('/chat', { state: { ask: { question: draft.trim(), purpose, scopes } } })
  }

  return (
    <>
      <TopBar onMenu={openNav} title="Home" subtitle="Your knowledge workspace">
        <Button size="sm" icon={RefreshCw} onClick={saved.reload} aria-label="Refresh dashboard">Refresh</Button>
      </TopBar>
      <HomeBody
        greeting={greeting(new Date().getHours())}
        name={firstName(user?.full_name)}
        summary={summary}
        askSlot={
          <Composer
            role={role}
            value={draft}
            onChange={setDraft}
            onSubmit={ask}
            onStop={() => {}}
            busy={false}
            purpose={purpose}
            onPurposeChange={setPurpose}
            scopes={scopes}
            onScopesChange={setScopes}
            focusToken={0}
            placeholder="Ask anything about the documents you can access"
            idPrefix="home"
          />
        }
        savedCount={saved.status === 'ready' ? saved.items.length : null}
        collections={collections}
        counts={counts}
        onAskCollection={(id) => navigate('/chat', { state: { scopes: [id] } })}
        tiles={tiles}
        activity={activity}
        activityStatus={saved.status}
      />
    </>
  )
}

function AdminHome() {
  const documents = useDocuments()
  const queries = useQueryTotals()
  return <HomeView admin documents={documents} queries={queries} />
}

export default function HomePage() {
  const { role } = useAuth()
  return role === 'admin' ? <AdminHome /> : <HomeView admin={false} />
}
