// A UI-side copy of the backend's access policy.
//
// IMPORTANT: this file only decides what the interface OFFERS. The backend is
// the only authority. Every request is checked again on the server (session,
// role, account status, purpose, scope), so editing this file cannot grant access.
//
// The mirrored tables must match backend governance/access_control.py,
// governance/purpose_control.py. The backend has no
// endpoint that publishes them, so they are copied here.

export const SCOPES = [
  { id: 'academic_regulations', label: 'Academic regulations', hint: 'Rules, policies and examination regulations' },
  { id: 'course_materials', label: 'Course materials', hint: 'Syllabi, notes and teaching resources' },
  { id: 'research_documents', label: 'Research documents', hint: 'Papers, protocols and research guidance' },
  { id: 'administrative_documents', label: 'Administrative documents', hint: 'Internal administration and finance' },
]

export const PURPOSES = [
  { id: 'academic', label: 'Academic' },
  { id: 'research', label: 'Research' },
  { id: 'general', label: 'General' },
]

export const ROLE_POLICY = {
  student: {
    label: 'Student',
    scopes: ['academic_regulations', 'course_materials'],
    purposes: ['academic', 'general'],
    canManageDocuments: false,
  },
  researcher: {
    label: 'Researcher',
    scopes: ['research_documents', 'course_materials'],
    purposes: ['academic', 'research', 'general'],
    canManageDocuments: false,
  },
  admin: {
    label: 'Administrator',
    scopes: ['academic_regulations', 'course_materials', 'research_documents', 'administrative_documents'],
    purposes: ['academic', 'research', 'general'],
    canManageDocuments: true,
    canManageUsers: true,
  },
}

export function getPolicy(role) {
  return ROLE_POLICY[role] ?? null
}

export function roleLabel(role) {
  return ROLE_POLICY[role]?.label ?? 'Unknown'
}

export function allowedScopes(role) {
  return ROLE_POLICY[role]?.scopes ?? []
}

export function allowedPurposes(role) {
  return ROLE_POLICY[role]?.purposes ?? []
}

export function canManageDocuments(role) {
  return ROLE_POLICY[role]?.canManageDocuments === true
}

export function canManageUsers(role) {
  return ROLE_POLICY[role]?.canManageUsers === true
}

export function scopeLabel(scopeId) {
  return SCOPES.find((scope) => scope.id === scopeId)?.label ?? scopeId
}

export function purposeLabel(purposeId) {
  return PURPOSES.find((purpose) => purpose.id === purposeId)?.label ?? purposeId
}
