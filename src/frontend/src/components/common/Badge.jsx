export default function Badge({ tone = 'neutral', icon: Icon, children, title, className = '' }) {
  return (
    <span className={`badge ${tone !== 'neutral' ? `badge--${tone}` : ''} ${className}`} title={title}>
      {Icon ? <Icon size={12} aria-hidden="true" /> : null}
      {children}
    </span>
  )
}
