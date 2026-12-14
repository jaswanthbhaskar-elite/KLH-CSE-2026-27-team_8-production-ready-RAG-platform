import { Files, RefreshCw, ShieldAlert } from 'lucide-react'
import { useState } from 'react'
import { useOutletContext } from 'react-router-dom'

import { documentsApi } from '../api/index.js'
import Banner from '../components/common/Banner.jsx'
import Button from '../components/common/Button.jsx'
import { ConfirmDialog } from '../components/common/Modal.jsx'
import EmptyState from '../components/common/EmptyState.jsx'
import Skeleton from '../components/common/Skeleton.jsx'
import DocumentDetails from '../components/documents/DocumentDetails.jsx'
import DocumentTable from '../components/documents/DocumentTable.jsx'
import SystemStatus from '../components/documents/SystemStatus.jsx'
import UploadCard from '../components/documents/UploadCard.jsx'
import TopBar from '../components/layout/TopBar.jsx'
import { useToast } from '../context/ToastContext.jsx'
import { useDocuments } from '../hooks/useDocuments.js'
import { plural } from '../utils/format.js'

function Manager({ openNav }) {
  const { status, documents, error, reload } = useDocuments()
  const toast = useToast()
  const [details, setDetails] = useState(null)
  const [statusVersion, setStatusVersion] = useState(0)
  const refreshed = () => {
    reload({ quiet: true })
    setStatusVersion((value) => value + 1)
  }
  const [pendingDelete, setPendingDelete] = useState(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState(null)

  async function confirmDelete() {
    setDeleting(true)
    setDeleteError(null)
    try {
      const body = await documentsApi.remove({ documentId: pendingDelete.document_id })
      toast.success(`Deleted ${pendingDelete.filename} and ${plural(body.chunks_deleted, 'passage')}.`)
      setPendingDelete(null)
      refreshed()
    } catch (err) {
      setDeleteError(err?.message ?? 'The document could not be deleted.')
    } finally {
      setDeleting(false)
    }
  }

  return (
    <>
      <TopBar onMenu={openNav} title="Manage documents" subtitle="Upload, inspect and delete">
        <Button size="sm" icon={RefreshCw} onClick={() => reload()}>Refresh</Button>
      </TopBar>
      <div className="page">
        <div className="page__inner">
          <header className="page__head">
            <h2 className="page__title">Manage documents</h2>
            <p className="page__lead">Upload PDF or TXT files into one collection each. Roles can only search the collections they are allowed to see.</p>
          </header>

          <SystemStatus version={statusVersion} />

          <UploadCard onUploaded={refreshed} />

          <section aria-label="Uploaded documents" className="library">
            <h3 className="library__title">{status === 'ready' ? plural(documents.length, 'document') : 'Documents'}</h3>
            {status === 'loading' ? (
              <div className="library__skeleton">
                <Skeleton height={60} /><Skeleton height={60} /><Skeleton height={60} />
              </div>
            ) : null}
            {status === 'error' ? (
              <Banner tone="danger" role="alert" actions={<Button size="sm" onClick={() => reload()}>Try again</Button>}>
                {error?.message ?? 'The documents could not be loaded.'}
              </Banner>
            ) : null}
            {status === 'ready' && documents.length === 0 ? (
              <EmptyState icon={Files} title="No documents yet">Upload a PDF or TXT file above to add the first one.</EmptyState>
            ) : null}
            {status === 'ready' && documents.length > 0 ? (
              <DocumentTable documents={documents} onOpen={setDetails} onDelete={(doc) => { setDeleteError(null); setPendingDelete(doc) }} />
            ) : null}
          </section>
        </div>
      </div>

      {details ? <DocumentDetails summary={details} onClose={() => setDetails(null)} /> : null}
      {pendingDelete ? (
        <ConfirmDialog
          title="Delete this document?"
          confirmLabel="Delete document"
          busy={deleting}
          onConfirm={confirmDelete}
          onCancel={() => setPendingDelete(null)}
        >
          <strong>{pendingDelete.filename}</strong> and its {plural(pendingDelete.chunk_count, 'passage')} will be removed permanently.
          {deleteError ? <span className="confirm__error" role="alert">{deleteError}</span> : null}
        </ConfirmDialog>
      ) : null}
    </>
  )
}

export default function DocumentsPage() {
  const { openNav } = useOutletContext()
  return <Manager openNav={openNav} />
}
