import { Check, Copy } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

/** Shows `label` and copies `value`. Falls back quietly where clipboard access is blocked. */
export default function CopyButton({ value, label, title = 'Copy' }) {
  const [copied, setCopied] = useState(false)
  const timer = useRef(null)

  useEffect(() => () => clearTimeout(timer.current), [])

  async function copy() {
    try {
      await navigator.clipboard.writeText(value)
      setCopied(true)
      clearTimeout(timer.current)
      timer.current = setTimeout(() => setCopied(false), 1600)
    } catch {
      setCopied(false)
    }
  }

  return (
    <button type="button" className="copy-btn" onClick={copy} title={copied ? 'Copied' : title} aria-label={`${title}: ${value}`}>
      {label}
      {copied ? <Check size={12} aria-hidden="true" /> : <Copy size={12} aria-hidden="true" />}
    </button>
  )
}
