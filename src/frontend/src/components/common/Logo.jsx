export function LogoMark({ size = 28 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" className="logo-mark">
      <rect width="32" height="32" rx="8" fill="#171d20" />
      <rect x="0.5" y="0.5" width="31" height="31" rx="7.5" fill="none" stroke="rgba(255,255,255,0.1)" />
      <path d="M9 11.5 16 8l7 3.5-7 3.5-7-3.5Z" fill="#62c4b2" />
      <path d="m9 16 7 3.5 7-3.5" fill="none" stroke="#62c4b2" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" opacity=".7" />
      <path d="m9 20.5 7 3.5 7-3.5" fill="none" stroke="#62c4b2" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" opacity=".4" />
    </svg>
  )
}

export default function Logo() {
  return (
    <div className="logo">
      <LogoMark />
      <div className="logo__text">
        <span className="logo__name">Knowledge Platform</span>
        <span className="logo__sub">Governed retrieval</span>
      </div>
    </div>
  )
}
