import { Check, Library, Lock } from 'lucide-react'
import { useCallback, useId, useRef, useState } from 'react'

import { allowedScopes, roleLabel, SCOPES } from '../../config/roles.js'
import { useDismiss } from '../../hooks/useDismiss.js'

/**
 * Choose which collections to search. Collections the role cannot use are shown
 * locked (the UI mirrors the policy, the server enforces it).
 */
export default function ScopePicker({ role, value, onChange }) {
  const [open, setOpen] = useState(false)
  const ref = useRef(null)
  const listId = useId()
  const close = useCallback(() => setOpen(false), [])
  useDismiss(ref, close, open)

  const allowed = allowedScopes(role)
  const allSelected = value.length === allowed.length
  const summary =
    value.length === 0 ? 'Choose collections' : allSelected ? 'All my collections' : `${value.length} of ${allowed.length} collections`

  function toggle(id) {
    onChange(value.includes(id) ? value.filter((item) => item !== id) : [...value, id])
  }

  return (
    <div className="picker" ref={ref}>
      <button
        type="button"
        className={`picker__trigger ${value.length === 0 ? 'picker__trigger--warn' : ''}`}
        onClick={() => setOpen((current) => !current)}
        aria-haspopup="true"
        aria-expanded={open}
        aria-controls={listId}
      >
        <Library size={15} aria-hidden="true" />
        {summary}
      </button>

      {open ? (
        <div className="picker__menu" id={listId} role="group" aria-label="Collections to search">
          {SCOPES.map((scope) => {
            const permitted = allowed.includes(scope.id)
            const checked = permitted && value.includes(scope.id)
            return (
              <label key={scope.id} className={`picker__option ${permitted ? '' : 'picker__option--locked'}`}>
                <input
                  type="checkbox"
                  className="sr-only"
                  checked={checked}
                  disabled={!permitted}
                  onChange={() => toggle(scope.id)}
                />
                <span className={`picker__box ${checked ? 'picker__box--on' : ''}`} aria-hidden="true">
                  {permitted ? checked ? <Check size={12} /> : null : <Lock size={11} />}
                </span>
                <span className="picker__text">
                  <span className="picker__label">{scope.label}</span>
                  <span className="picker__hint">{permitted ? scope.hint : `Not available to the ${roleLabel(role)} role`}</span>
                </span>
              </label>
            )
          })}
        </div>
      ) : null}
    </div>
  )
}
