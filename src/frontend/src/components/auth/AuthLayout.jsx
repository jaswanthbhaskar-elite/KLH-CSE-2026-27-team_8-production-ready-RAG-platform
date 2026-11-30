import { LogoMark } from '../common/Logo.jsx'

/** Centered card used by every signed-out screen. */
export default function AuthLayout({ title, lead, children, footer, wide = false, variant = 'student', badge = null, switcher = null }) {
  return (
    <div className={`auth auth--${variant}`}>
      <div className={`auth__card ${wide ? 'auth__card--wide' : ''}`}>
        <div className="auth__brand">
          <LogoMark size={34} />
          <span>Knowledge Platform</span>
          {badge ? <span className="auth__badge">{badge}</span> : null}
        </div>
        {switcher}
        <h1 className="auth__title">{title}</h1>
        {lead ? <p className="auth__lead">{lead}</p> : null}
        {children}
      </div>
      {footer ? <p className="auth__footer">{footer}</p> : null}
    </div>
  )
}
