// Pure helpers for the Library (no React).

export function fileKind(doc) {
  const kind = String(doc?.file_type ?? '').replace('.', '').toUpperCase()
  return kind || 'FILE'
}

export function fileKinds(documents) {
  return [...new Set((documents ?? []).map(fileKind))].sort()
}

/** Search the file name; narrow by collection and file type. Empty filters match everything. */
export function filterDocuments(documents, { query = '', scope = 'all', kind = 'all' } = {}) {
  const needle = String(query).trim().toLowerCase()
  return (documents ?? []).filter(
    (doc) =>
      (scope === 'all' || doc.knowledge_scope === scope) &&
      (kind === 'all' || fileKind(doc) === kind) &&
      (!needle || String(doc.filename ?? '').toLowerCase().includes(needle)),
  )
}

export const SORTS = [
  { id: 'newest', label: 'Newest first' },
  { id: 'name', label: 'Name' },
  { id: 'size', label: 'Largest first' },
]

export function sortDocuments(documents, sort = 'newest') {
  const list = [...(documents ?? [])]
  if (sort === 'name') return list.sort((a, b) => String(a.filename).localeCompare(String(b.filename)))
  if (sort === 'size') return list.sort((a, b) => (b.file_size_bytes ?? 0) - (a.file_size_bytes ?? 0))
  return list.sort((a, b) => String(b.uploaded_at).localeCompare(String(a.uploaded_at)))
}

/** Collections (from the role policy) whose name or description matches the search box. */
export function filterCollections(collections, query = '') {
  const needle = String(query).trim().toLowerCase()
  if (!needle) return collections
  return collections.filter((scope) => `${scope.label} ${scope.hint}`.toLowerCase().includes(needle))
}
