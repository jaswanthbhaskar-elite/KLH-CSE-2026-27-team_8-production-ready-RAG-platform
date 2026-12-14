// The sidebar's structure as plain data, so which links each role sees can be tested.
// This only decides what the interface OFFERS; the server enforces access on every request.

import { canManageDocuments, canManageUsers } from '../config/roles.js'

export const NAV_ITEMS = {
  home: { id: 'home', to: '/', label: 'Home', end: true },
  chat: { id: 'chat', to: '/chat', label: 'Chat' },
  library: { id: 'library', to: '/library', label: 'Library' },
  saved: { id: 'saved', to: '/saved', label: 'Saved answers' },
  analytics: { id: 'analytics', to: '/analytics', label: 'Analytics' },
  documents: { id: 'documents', to: '/documents', label: 'Manage documents' },
  investigate: { id: 'investigate', to: '/investigations', label: 'Investigations' },
  users: { id: 'users', to: '/users', label: 'User & Access Management' },
  notifications: { id: 'notifications', to: '/notifications', label: 'Notifications' },
  alerts: { id: 'alerts', to: '/student-alerts', label: 'Student alerts' },
}

export function navGroups(role) {
  const groups = [{ id: 'workspace', title: 'Workspace', items: [NAV_ITEMS.home, NAV_ITEMS.chat, NAV_ITEMS.library, NAV_ITEMS.saved] }]
  if (role === 'student') groups[0].items.push(NAV_ITEMS.notifications)
  const admin = []
  if (canManageUsers(role)) admin.push(NAV_ITEMS.analytics)
  if (canManageUsers(role)) admin.push(NAV_ITEMS.investigate)
  if (canManageDocuments(role)) admin.push(NAV_ITEMS.documents)
  if (canManageUsers(role)) admin.push(NAV_ITEMS.alerts)
  if (canManageUsers(role)) admin.push(NAV_ITEMS.users)
  if (admin.length) groups.push({ id: 'admin', title: 'Administration', items: admin })
  return groups
}

/** Is this nav item the current page? Chat also covers /c/:id, Library also covers its own sub-paths. */
export function isActivePath(item, pathname) {
  if (item.id === 'home') return pathname === '/'
  if (item.id === 'chat') return pathname === '/chat' || pathname.startsWith('/c/')
  return pathname === item.to || pathname.startsWith(`${item.to}/`)
}

/** The header title for a path. Chat pages set their own (the conversation title). */
export function pageTitle(pathname) {
  if (pathname === '/') return 'Home'
  if (pathname === '/chat' || pathname.startsWith('/c/')) return 'Chat'
  const item = Object.values(NAV_ITEMS).find((entry) => entry.id !== 'home' && isActivePath(entry, pathname))
  return item?.label ?? 'Workspace'
}
