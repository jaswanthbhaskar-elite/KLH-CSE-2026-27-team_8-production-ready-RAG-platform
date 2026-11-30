import { FlaskConical, GraduationCap, Shield, UserRound } from 'lucide-react'

const ICONS = { student: GraduationCap, researcher: FlaskConical, admin: Shield }

export default function RoleIcon({ role, size = 16 }) {
  const Icon = ICONS[role] ?? UserRound
  return <Icon size={size} aria-hidden="true" />
}
