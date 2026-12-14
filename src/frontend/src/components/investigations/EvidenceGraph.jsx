import { useMemo, useState } from 'react'

import { canonicalKind, KIND_META, kindLabel, layoutGraph, neighbourhood, scopeLabel, shorten, whereText } from '../../utils/investigation.js'

const COLUMN_TITLES = { document: 'Documents', claim: 'Claims (quoted)', finding: 'Findings (for review)' }

function Details({ node, report }) {
  if (!node) return <p className="eg__hint">Select a document, claim or finding to see how it connects and what it cites.</p>
  if (node.type === 'document') {
    const claims = report.claims.filter((c) => `D:${c.document_id}` === node.id)
    return (
      <div className="eg__detail">
        <h3>{node.label}</h3>
        <p className="eg__sub">Document · {scopeLabel(node.scope)}</p>
        <p>{claims.length} quoted claim{claims.length === 1 ? '' : 's'} from this document.</p>
      </div>
    )
  }
  if (node.type === 'claim') {
    const claim = report.claims.find((c) => c.claim_id === node.id)
    if (!claim) return null
    return (
      <div className="eg__detail">
        <h3>{claim.claim_id}: {claim.claim}</h3>
        <blockquote className="eg__quote">{claim.quote}</blockquote>
        <p className="eg__sub">{whereText(claim)} · quote found word for word in the passage{claim.source_available === false ? ' · document since deleted' : ''}</p>
      </div>
    )
  }
  const finding = report.findings.find((f) => f.finding_id === node.id)
  if (!finding) return null
  return (
    <div className="eg__detail">
      <h3>{finding.label}</h3>
      <p>{finding.explanation || finding.summary}</p>
      <p className="eg__sub">Proposed by the model. Not established. Needs human review.</p>
      <ul className="eg__cites">
        {finding.evidence.map((e) => (
          <li key={e.claim_id}><strong>{e.claim_id}</strong> {whereText(e)}<blockquote className="eg__quote">{e.quote}</blockquote></li>
        ))}
      </ul>
    </div>
  )
}

/**
 * The evidence relationship graph: documents state claims, findings point at the claims they rest on.
 * It draws only what the report contains. Selecting a node (click, or Enter/Space) lights its neighbours and
 * shows the cited text; the kind filters hide findings of a kind without changing the report.
 */
export default function EvidenceGraph({ report, initialSelected = null }) {
  const [selected, setSelected] = useState(initialSelected)
  const [hidden, setHidden] = useState([])
  const graph = report.graph
  const visibleNodes = graph.nodes.filter((n) => !(n.type === 'finding' && hidden.includes(n.kind)))
  const visibleIds = new Set(visibleNodes.map((n) => n.id))
  const view = useMemo(() => ({ nodes: visibleNodes, edges: graph.edges.filter((e) => visibleIds.has(e.source) && visibleIds.has(e.target)) }), [graph, hidden]) // eslint-disable-line react-hooks/exhaustive-deps
  const layout = useMemo(() => layoutGraph(view), [view])
  const near = selected && visibleIds.has(selected) ? neighbourhood(view, selected) : null
  const kinds = [...new Set(graph.nodes.filter((n) => n.type === 'finding').map((n) => n.kind))]
  const node = selected ? graph.nodes.find((n) => n.id === selected) : null

  if (graph.nodes.length === 0) return <p className="eg__hint">There is nothing to draw: no claim could be confirmed from the retrieved passages.</p>

  const pick = (id) => setSelected((current) => (current === id ? null : id))
  const dim = (id) => (near && !near.ids.has(id) ? ' eg__node--dim' : '')

  return (
    <div className="eg">
      {kinds.length > 0 ? (
        <fieldset className="eg__filters">
          <legend>Show findings</legend>
          {kinds.map((kind) => (
            <label key={kind} className={`eg__chip eg__chip--${KIND_META[canonicalKind(kind)]?.tone ?? 'info'}`}>
              <input type="checkbox" checked={!hidden.includes(kind)} onChange={() => setHidden((list) => (list.includes(kind) ? list.filter((k) => k !== kind) : [...list, kind]))} />
              {kindLabel(kind)}
            </label>
          ))}
        </fieldset>
      ) : null}
      <div className="eg__canvas">
        <svg viewBox={`0 0 ${layout.width} ${layout.height}`} role="group" aria-label="Evidence relationship graph" className="eg__svg">
          {Object.entries(COLUMN_TITLES).map(([type, title], i) => (
            <text key={type} x={[106, layout.width / 2, layout.width - 106][i]} y={18} className="eg__col" textAnchor="middle">{title}</text>
          ))}
          {view.edges.map((edge) => {
            const a = layout.positions[edge.source]
            const b = layout.positions[edge.target]
            if (!a || !b) return null
            const on = near?.edgeKeys.has(`${edge.source}>${edge.target}`)
            const mid = (a.x + b.x) / 2
            return (
              <path key={`${edge.source}>${edge.target}`} d={`M${a.x},${a.y} C${mid},${a.y} ${mid},${b.y} ${b.x},${b.y}`}
                className={`eg__edge eg__edge--${canonicalKind(edge.relation)}${on ? ' eg__edge--on' : ''}${near && !on ? ' eg__edge--dim' : ''}`} />
            )
          })}
          {view.nodes.map((n) => {
            const p = layout.positions[n.id]
            const w = n.type === 'claim' ? 250 : n.type === 'finding' ? 200 : 160
            const label = n.type === 'finding' ? `${kindLabel(n.kind)} · ${n.id}` : shorten(n.label, n.type === 'claim' ? 34 : 20)
            return (
              <g key={n.id} transform={`translate(${p.x - w / 2},${p.y - 20})`} tabIndex={0} role="button" aria-pressed={selected === n.id}
                aria-label={`${n.type}: ${shorten(n.label, 80)}`}
                className={`eg__node eg__node--${n.type}${n.kind ? ` eg__node--${canonicalKind(n.kind)}` : ''}${n.origin && n.origin !== 'original' ? ' eg__node--new' : ''}${selected === n.id ? ' eg__node--on' : ''}${dim(n.id)}`}
                onClick={() => pick(n.id)} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(n.id) } }}>
                <rect width={w} height={40} rx={10} />
                <text x={w / 2} y={24} textAnchor="middle">{label}</text>
                {n.origin && n.origin !== 'original' ? <text x={w - 8} y={11} textAnchor="end" className="eg__new">new</text> : null}
                <title>{`${n.label}${n.origin && n.origin !== 'original' ? ' (added by a follow-up)' : ''}`}</title>
              </g>
            )
          })}
        </svg>
      </div>
      <div className="eg__panel" aria-live="polite"><Details node={node} report={report} /></div>
    </div>
  )
}
