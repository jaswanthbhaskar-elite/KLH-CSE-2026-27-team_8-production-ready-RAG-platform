import { CircleAlert, CircleCheck, Info, TriangleAlert } from 'lucide-react'

const ICONS = { info: Info, warn: TriangleAlert, danger: CircleAlert, success: CircleCheck }

export default function Banner({ tone = 'info', children, actions, role }) {
  const Icon = ICONS[tone] ?? Info
  return (
    <div className={`banner banner--${tone}`} role={role}>
      <Icon size={16} aria-hidden="true" />
      <div>
        {children}
        {actions ? <div className="banner__actions">{actions}</div> : null}
      </div>
    </div>
  )
}
