import { Lock } from 'lucide-react'

import { allowedScopes, roleLabel, SCOPES } from '../../config/roles.js'

const EXAMPLES = {
  student: ['What are the examination hall rules?', 'When is the tuition fee deadline?', 'How is attendance calculated for internal marks?'],
  researcher: [
    'What approvals are needed before collecting data from participants?',
    'How should research data be stored?',
    'Which course materials cover research methods?',
  ],
  admin: ['What is the process for approving departmental spending?', 'Summarise the attendance regulations.', 'Which documents mention hostel allocation?'],
}

export default function EmptyChat({ role, onPick }) {
  const allowed = allowedScopes(role)

  return (
    <div className="empty-chat">
      <h2 className="empty-chat__title">Search what your role is allowed to see</h2>
      <p className="empty-chat__lead">
        Each question is checked against your role and purpose before any document is searched. A local language model then
        answers from the passages it finds and cites them. If the documents do not say, it tells you instead of guessing.
      </p>

      <div className="empty-chat__scopes" aria-label={`Collections for the ${roleLabel(role)} role`}>
        {SCOPES.map((scope) =>
          allowed.includes(scope.id) ? (
            <span key={scope.id} className="chip chip--on">
              {scope.label}
            </span>
          ) : (
            <span key={scope.id} className="chip chip--locked" title={`Not available to the ${roleLabel(role)} role`}>
              <Lock size={11} aria-hidden="true" />
              {scope.label}
            </span>
          ),
        )}
      </div>

      <div className="examples" role="group" aria-label="Example questions">
        <p className="examples__title">Example questions</p>
        {EXAMPLES[role]?.map((example) => (
          <button key={example} type="button" className="example" onClick={() => onPick(example)}>
            {example}
          </button>
        ))}
      </div>
    </div>
  )
}
