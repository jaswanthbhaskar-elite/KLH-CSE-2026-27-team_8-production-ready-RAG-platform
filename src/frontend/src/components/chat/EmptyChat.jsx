import { CornerDownRight, Lock } from 'lucide-react'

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

export default function EmptyChat({ role, onPick, children }) {
  const allowed = allowedScopes(role)

  return (
    <div className="empty-chat">
      <h2 className="empty-chat__title">What would you like to know?</h2>
      <p className="empty-chat__lead">
        Answers are written from the passages found in your collections, with the source file and page cited. If the documents
        do not say, you will be told instead of getting a guess.
      </p>

      <div className="empty-chat__console">{children}</div>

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
        <p className="examples__title">Try asking</p>
        {EXAMPLES[role]?.map((example) => (
          <button key={example} type="button" className="example" onClick={() => onPick(example)}>
            <CornerDownRight size={15} aria-hidden="true" />
            {example}
          </button>
        ))}
      </div>
    </div>
  )
}
