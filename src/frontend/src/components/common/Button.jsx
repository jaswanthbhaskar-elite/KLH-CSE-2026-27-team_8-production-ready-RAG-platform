export default function Button({ variant = 'secondary', size, icon: Icon, children, className = '', type = 'button', ...props }) {
  const classes = ['btn', variant !== 'secondary' && `btn--${variant}`, size === 'sm' && 'btn--sm', className]
    .filter(Boolean)
    .join(' ')
  return (
    <button type={type} className={classes} {...props}>
      {Icon ? <Icon size={size === 'sm' ? 14 : 16} aria-hidden="true" /> : null}
      {children}
    </button>
  )
}

export function IconButton({ icon: Icon, label, size = 'md', className = '', ...props }) {
  return (
    <button
      type="button"
      className={`icon-btn ${size === 'sm' ? 'icon-btn--sm' : ''} ${className}`}
      aria-label={label}
      title={label}
      {...props}
    >
      <Icon size={size === 'sm' ? 15 : 18} aria-hidden="true" />
    </button>
  )
}
