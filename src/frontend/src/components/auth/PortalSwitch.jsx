import { GraduationCap, ShieldCheck } from 'lucide-react'
import { Link } from 'react-router-dom'

/** Two clearly separate entrances. Both are plain links, so each has its own address. */
export default function PortalSwitch({ current }) {
  return (
    <nav className="portal-switch" aria-label="Choose how to sign in">
      <Link to="/login" className="portal-switch__item" aria-current={current === 'student' ? 'page' : undefined}>
        <GraduationCap size={15} aria-hidden="true" />
        Student
      </Link>
      <Link to="/login/admin" className="portal-switch__item" aria-current={current === 'admin' ? 'page' : undefined}>
        <ShieldCheck size={15} aria-hidden="true" />
        Administrator
      </Link>
    </nav>
  )
}
