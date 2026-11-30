export default function EmptyState({ icon: Icon, title, children, actions }) {
  return (
    <div className="state">
      {Icon ? (
        <div className="state__icon">
          <Icon size={20} aria-hidden="true" />
        </div>
      ) : null}
      <h2 className="state__title">{title}</h2>
      {children ? <p className="state__body">{children}</p> : null}
      {actions ? <div className="state__actions">{actions}</div> : null}
    </div>
  )
}
