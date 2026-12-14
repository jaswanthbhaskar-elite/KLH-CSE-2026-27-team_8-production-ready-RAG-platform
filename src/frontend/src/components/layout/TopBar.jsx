import { Menu } from 'lucide-react'

import { IconButton } from '../common/Button.jsx'

/** The page header: a breadcrumb-style path on the left, a short context line, and page actions on the right. */
export default function TopBar({ onMenu, title, subtitle, children }) {
  return (
    <header className="topbar">
      <IconButton icon={Menu} label="Open menu" className="topbar__menu" onClick={onMenu} />
      <div className="topbar__heading">
        <span className="topbar__root" aria-hidden="true">workspace</span>
        <span className="topbar__sep" aria-hidden="true">/</span>
        <h1 className="topbar__title">{title}</h1>
        {subtitle ? <p className="topbar__sub">{subtitle}</p> : null}
      </div>
      <div className="topbar__end">{children}</div>
    </header>
  )
}
