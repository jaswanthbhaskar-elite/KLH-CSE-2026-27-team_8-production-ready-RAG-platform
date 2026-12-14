import { Square } from 'lucide-react'
import { useEffect, useState } from 'react'

import Button from '../common/Button.jsx'

/** Shown while a /query request is running. It reports only what is known: that it is waiting. */
export default function ThinkingIndicator({ onStop }) {
  const [seconds, setSeconds] = useState(0)

  useEffect(() => {
    const timer = setInterval(() => setSeconds((value) => value + 1), 1000)
    return () => clearInterval(timer)
  }, [])

  return (
    <div className="thinking" role="status" aria-live="polite">
      <div className="thinking__row">
        <span className="thinking__bars" aria-hidden="true">
          <i />
          <i />
          <i />
        </span>
        <span>Searching your collections and writing an answer<span className="thinking__time"> · {seconds}s</span></span>
        <Button size="sm" variant="ghost" icon={Square} onClick={onStop}>
          Stop
        </Button>
      </div>
      <div className="thinking__lines" aria-hidden="true">
        <i /><i /><i />
      </div>
      {seconds >= 6 ? (
        <p className="thinking__hint">
          Still working. The first search after the server starts is slower because it loads the models.
        </p>
      ) : null}
    </div>
  )
}
