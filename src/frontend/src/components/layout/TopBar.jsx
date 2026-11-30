import { Menu } from 'lucide-react'

import { IconButton } from '../common/Button.jsx'

export default function TopBar({ onMenu, title, children }) {
  return (
    <header className="topbar">
      <IconButton icon={Menu} label="Open menu" className="topbar__menu" onClick={onMenu} />
      <h1 className="topbar__title">{title}</h1>
      <div className="topbar__end">{children}</div>
    </header>
  )
}
