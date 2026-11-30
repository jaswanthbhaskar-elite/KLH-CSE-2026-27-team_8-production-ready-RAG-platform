import { X } from 'lucide-react'
import { useEffect, useState } from 'react'

import { plural } from '../../utils/format.js'
import { IconButton } from '../common/Button.jsx'
import SourceCard from './SourceCard.jsx'

/** Docked panel (wide screens), slide-over (medium) or bottom sheet (phones): CSS decides. */
export default function SourcePanel({ sources, focusKey, onClose }) {
  const [openKeys, setOpenKeys] = useState(() => new Set(focusKey ? [focusKey] : []))

  useEffect(() => {
    if (focusKey) setOpenKeys((current) => new Set(current).add(focusKey))
  }, [focusKey])

  useEffect(() => {
    function onKeyDown(event) {
      if (event.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [onClose])

  function toggle(key) {
    setOpenKeys((current) => {
      const next = new Set(current)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  }

  return (
    <>
      <div className="panel-scrim" onClick={onClose} aria-hidden="true" />
      <aside className="source-panel" aria-label="Retrieved sources">
        <header className="source-panel__head">
          <div>
            <h2 className="source-panel__title">Sources</h2>
            <p className="source-panel__count">{plural(sources.length, 'passage')} retrieved for this question</p>
          </div>
          <IconButton icon={X} label="Close sources" onClick={onClose} />
        </header>

        <div className="source-panel__scroll">
          <div className="source-panel__list">
            {sources.map((source, index) => (
              <SourceCard
                key={source.key}
                source={source}
                rank={index + 1}
                expanded={openKeys.has(source.key)}
                focused={focusKey === source.key}
                onToggle={() => toggle(source.key)}
              />
            ))}
          </div>
          <p className="source-panel__note">
            Passages are ranked by similarity to your question. Relevance is a similarity score, not a measure of whether the
            passage answers it. Excerpts show the first 200 characters of each retrieved passage.
          </p>
        </div>
      </aside>
    </>
  )
}
