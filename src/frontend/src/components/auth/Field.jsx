import { Eye, EyeOff } from 'lucide-react'
import { useId, useState } from 'react'

/** Label, input, hint and error message tied together for screen readers. */
export default function Field({ label, error, hint, type = 'text', as = 'input', children, ...props }) {
  const id = useId()
  const [shown, setShown] = useState(false)
  const isPassword = type === 'password'
  const describedBy = [error && `${id}-error`, hint && `${id}-hint`].filter(Boolean).join(' ') || undefined

  return (
    <div className={`form-field ${error ? 'form-field--error' : ''}`}>
      <label htmlFor={id} className="form-field__label">
        {label}
      </label>
      <div className="form-field__control">
        {as === 'select' ? (
          <select id={id} className="form-field__input" aria-invalid={Boolean(error)} aria-describedby={describedBy} {...props}>
            {children}
          </select>
        ) : (
          <input
            id={id}
            className="form-field__input"
            type={isPassword && shown ? 'text' : type}
            aria-invalid={Boolean(error)}
            aria-describedby={describedBy}
            {...props}
          />
        )}
        {isPassword ? (
          <button
            type="button"
            className="form-field__toggle"
            onClick={() => setShown((value) => !value)}
            aria-label={shown ? 'Hide password' : 'Show password'}
            aria-pressed={shown}
          >
            {shown ? <EyeOff size={16} aria-hidden="true" /> : <Eye size={16} aria-hidden="true" />}
          </button>
        ) : null}
      </div>
      {hint && !error ? (
        <p id={`${id}-hint`} className="form-field__hint">
          {hint}
        </p>
      ) : null}
      {error ? (
        <p id={`${id}-error`} className="form-field__error" role="alert">
          {error}
        </p>
      ) : null}
    </div>
  )
}
