export function LogoMark({ size = 28 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" className="logo-mark">
      <rect width="32" height="32" rx="8" style={{ fill: 'var(--logo-bg)' }} />
      <rect x="0.5" y="0.5" width="31" height="31" rx="7.5" fill="none" style={{ stroke: 'var(--logo-line)' }} />
      <path d="M9 11.5 16 8l7 3.5-7 3.5-7-3.5Z" style={{ fill: 'var(--logo-a)' }} />
      <path d="m9 16 7 3.5 7-3.5" fill="none" style={{ stroke: 'var(--logo-a)' }} strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" opacity=".75" />
      <path d="m9 20.5 7 3.5 7-3.5" fill="none" style={{ stroke: 'var(--logo-b)' }} strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

export default function Logo() {
  return (
    <div className="logo">
      <LogoMark />
      <div className="logo__text">
        <span className="logo__name">Knowledge Workspace</span>
        <span className="logo__sub">KLH University</span>
      </div>
    </div>
  )
}
