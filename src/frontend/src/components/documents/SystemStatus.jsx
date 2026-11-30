import { Cpu, DatabaseZap, RefreshCw } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'

import { adminApi } from '../../api/index.js'
import { scopeLabel } from '../../config/roles.js'
import { useToast } from '../../context/ToastContext.jsx'
import Badge from '../common/Badge.jsx'
import Banner from '../common/Banner.jsx'
import Button from '../common/Button.jsx'
import { plural } from '../../utils/format.js'

const STATE_TEXT = {
  ok: ['success', 'Up to date'],
  missing: ['warn', 'Not built'],
  stale: ['warn', 'Out of date'],
  orphaned: ['warn', 'Needs cleanup'],
  damaged: ['danger', 'Damaged'],
  empty: ['neutral', 'No documents'],
}

function useStatus(load, version) {
  const [state, setState] = useState({ status: 'loading', data: null, error: null })
  const reload = useCallback(async () => {
    setState((s) => ({ ...s, status: 'loading' }))
    try {
      setState({ status: 'ready', data: await load(), error: null })
    } catch (error) {
      setState({ status: 'error', data: null, error })
    }
  }, [load])
  useEffect(() => {
    reload()
  }, [reload, version])
  return { ...state, reload }
}

const loadIndex = () => adminApi.indexStatus()
const loadLlm = () => adminApi.llmStatus()

function IndexCard({ version, onChanged }) {
  const { status, data, error, reload } = useStatus(loadIndex, version)
  const toast = useToast()
  const [rebuilding, setRebuilding] = useState(false)
  const [rebuildError, setRebuildError] = useState(null)

  async function rebuild() {
    setRebuilding(true)
    setRebuildError(null)
    try {
      const result = await adminApi.rebuildIndex()
      toast.success(`Search index rebuilt for ${plural(Object.keys(result.built).length, 'collection')}.`)
      await reload()
      onChanged?.()
    } catch (err) {
      setRebuildError(err?.message ?? 'The index could not be rebuilt.')
    } finally {
      setRebuilding(false)
    }
  }

  return (
    <section className="status-card" aria-label="Search index">
      <header className="status-card__head">
        <DatabaseZap size={16} aria-hidden="true" />
        <h3>Search index</h3>
        {data ? (
          <Badge tone={data.needs_rebuild ? 'warn' : 'success'}>{data.needs_rebuild ? 'Rebuild needed' : 'Up to date'}</Badge>
        ) : null}
      </header>

      {status === 'error' ? <Banner tone="danger" role="alert">{error?.message}</Banner> : null}
      {data ? (
        <ul className="status-list">
          {data.scopes.map((item) => {
            const [tone, text] = STATE_TEXT[item.state] ?? ['neutral', item.state]
            return (
              <li key={item.scope}>
                <span>{scopeLabel(item.scope)}</span>
                <span className="status-list__count">{plural(item.sqlite_chunks, 'passage')}</span>
                <Badge tone={tone}>{text}</Badge>
              </li>
            )
          })}
        </ul>
      ) : null}

      <p className="status-card__note">
        Uploads and deletions change what is stored. Rebuild the index so questions can find new documents.
        {rebuilding ? ' This can take a minute while passages are embedded.' : ''}
      </p>
      {rebuildError ? <Banner tone="danger" role="alert">{rebuildError}</Banner> : null}
      <Button size="sm" variant={data?.needs_rebuild ? 'primary' : 'secondary'} icon={RefreshCw} onClick={rebuild} disabled={rebuilding}>
        {rebuilding ? 'Rebuilding' : 'Rebuild search index'}
      </Button>
    </section>
  )
}

function ModelCard() {
  const { status, data, error, reload } = useStatus(loadLlm, 0)
  const ready = data?.model_ready
  return (
    <section className="status-card" aria-label="Language model">
      <header className="status-card__head">
        <Cpu size={16} aria-hidden="true" />
        <h3>Language model</h3>
        {status === 'loading' ? <Badge>Checking</Badge> : null}
        {data ? <Badge tone={ready ? 'success' : 'danger'}>{ready ? 'Ready' : data.reachable ? 'Model unavailable' : 'Ollama offline'}</Badge> : null}
      </header>

      {status === 'error' ? <Banner tone="danger" role="alert">{error?.message}</Banner> : null}
      {data && ready ? (
        <p className="status-card__note">
          Answers are written by <span className="mono">{data.model}</span> running locally through Ollama.
        </p>
      ) : null}
      {data && !ready ? (
        <>
          <p className="status-card__note">{data.detail ?? 'The language model is not ready.'} Questions will return their sources without an answer.</p>
          {data.installed_models.length > 0 ? (
            <p className="status-card__note">
              Installed models: <span className="mono">{data.installed_models.join(', ')}</span>
            </p>
          ) : null}
        </>
      ) : null}
      <Button size="sm" icon={RefreshCw} onClick={reload}>Check again</Button>
    </section>
  )
}

export default function SystemStatus({ version, onIndexChanged }) {
  return (
    <div className="status-grid">
      <IndexCard version={version} onChanged={onIndexChanged} />
      <ModelCard />
    </div>
  )
}
