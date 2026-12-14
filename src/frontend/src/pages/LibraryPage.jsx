import { RefreshCw } from 'lucide-react'
import { useMemo, useState } from 'react'
import { useNavigate, useOutletContext } from 'react-router-dom'

import Button from '../components/common/Button.jsx'
import DocumentDetails from '../components/documents/DocumentDetails.jsx'
import LibraryBody from '../components/library/LibraryBody.jsx'
import TopBar from '../components/layout/TopBar.jsx'
import { SCOPES, allowedScopes, canManageDocuments } from '../config/roles.js'
import { useAuth } from '../context/AuthContext.jsx'
import { useDocuments } from '../hooks/useDocuments.js'
import { collectionCounts } from '../utils/home.js'
import { filterCollections, filterDocuments, sortDocuments } from '../utils/library.js'

/** Administrators: the list comes from GET /documents (admin only on the server). Others: the role's collections. */
function AdminLibrary({ openNav }) {
  const docs = useDocuments()
  return <LibraryView openNav={openNav} admin docs={docs} />
}

function LibraryView({ openNav, admin, docs }) {
  const { role } = useAuth()
  const navigate = useNavigate()
  const [query, setQuery] = useState('')
  const [scope, setScope] = useState('all')
  const [kind, setKind] = useState('all')
  const [sort, setSort] = useState('newest')
  const [details, setDetails] = useState(null)

  const collections = SCOPES.filter((item) => allowedScopes(role).includes(item.id))
  const documents = docs?.documents ?? []
  const visible = useMemo(() => sortDocuments(filterDocuments(documents, { query, scope, kind }), sort), [documents, query, scope, kind, sort])

  return (
    <>
      <TopBar onMenu={openNav} title="Library" subtitle={admin ? 'All documents and collections' : 'Collections you can search'}>
        {admin ? <Button size="sm" icon={RefreshCw} onClick={() => docs.reload()}>Refresh</Button> : null}
      </TopBar>
      <LibraryBody
        role={role}
        admin={admin}
        collections={collections}
        status={docs?.status ?? 'ready'}
        documents={documents}
        visible={visible}
        error={docs?.error ?? null}
        counts={admin ? collectionCounts(documents) : null}
        query={query}
        onQuery={setQuery}
        scope={scope}
        onScope={setScope}
        kind={kind}
        onKind={setKind}
        sort={sort}
        onSort={setSort}
        onRetry={() => docs.reload()}
        onAskCollection={(id) => navigate('/chat', { state: { scopes: [id] } })}
        onOpenDocument={setDetails}
        visibleCollections={filterCollections(SCOPES, query)}
      />
      {admin && details ? <DocumentDetails summary={details} onClose={() => setDetails(null)} /> : null}
    </>
  )
}

export default function LibraryPage() {
  const { openNav } = useOutletContext()
  const { role } = useAuth()
  return canManageDocuments(role) ? <AdminLibrary openNav={openNav} /> : <LibraryView openNav={openNav} admin={false} />
}
