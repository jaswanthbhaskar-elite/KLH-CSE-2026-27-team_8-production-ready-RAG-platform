import { Building2, BookOpen, FlaskConical, Layers, Scale } from 'lucide-react'

/** One icon per collection, shared by Home and Library so a collection looks the same everywhere. */
export const COLLECTION_ICON = {
  academic_regulations: Scale,
  course_materials: BookOpen,
  research_documents: FlaskConical,
  administrative_documents: Building2,
}
export const ALL_COLLECTIONS_ICON = Layers

/** Each collection keeps one hue everywhere it appears (ledger, library index, evidence), so it is recognisable at a glance. */
export const COLLECTION_HUE = {
  academic_regulations: 'violet',
  course_materials: 'cyan',
  research_documents: 'lime',
  administrative_documents: 'amber',
}
export const hueClass = (id) => `hue hue--${COLLECTION_HUE[id] ?? 'violet'}`
