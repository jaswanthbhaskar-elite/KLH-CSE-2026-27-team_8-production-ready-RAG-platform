import { ShieldAlert } from 'lucide-react'

import { useIdentity } from '../../context/IdentityContext.jsx'
import { getPolicy, IDENTITIES, roleLabel, scopeLabel } from '../../config/roles.js'
import { LogoMark } from '../common/Logo.jsx'
import RoleIcon from '../common/RoleIcon.jsx'

/** First screen: choose which development identity to send to the backend. */
export default function IdentityGate() {
  const { signIn } = useIdentity()

  return (
    <div className="gate">
      <div className="gate__inner">
        <LogoMark size={40} />
        <h1 className="gate__title">Choose a development identity</h1>
        <p className="gate__lead">
          This prototype has no sign-in. The backend trusts the user ID it receives, so anyone can pick any role. Use it
          to see what each role is allowed to search and manage.
        </p>

        <ul className="gate__list">
          {IDENTITIES.map((identity) => {
            const policy = getPolicy(identity.role)
            return (
              <li key={identity.userId}>
                <button type="button" className="gate__card" onClick={() => signIn(identity.userId)}>
                  <span className="avatar avatar--lg">
                    <RoleIcon role={identity.role} size={20} />
                  </span>
                  <span className="gate__card-body">
                    <span className="gate__card-head">
                      <span className="gate__card-role">{roleLabel(identity.role)}</span>
                      <span className="mono gate__card-id">{identity.userId}</span>
                    </span>
                    <span className="gate__card-summary">{identity.summary}</span>
                    <span className="gate__chips">
                      {policy.scopes.map((scope) => (
                        <span key={scope} className="chip">
                          {scopeLabel(scope)}
                        </span>
                      ))}
                    </span>
                  </span>
                </button>
              </li>
            )
          })}
        </ul>

        <p className="gate__warning">
          <ShieldAlert size={15} aria-hidden="true" />
          Not production authentication. Access rules are still enforced by the server on every request.
        </p>
      </div>
    </div>
  )
}
