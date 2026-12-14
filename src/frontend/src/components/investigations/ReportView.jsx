import { AlertTriangle, ChevronRight } from 'lucide-react'

import { canonicalKind, claimIndex, CONFIDENCE_TEXT, groupFindings, groupRecommendations, issueOf, kindLabel, leadSentences, MODE_LABEL, OUTCOME_TEXT, retrievalText, scopeLabel, splitFindings, summaryOf, tallyText, unknownsOf, whereText } from '../../utils/investigation.js'
import Banner from '../common/Banner.jsx'
import ComparisonMatrix from './ComparisonMatrix.jsx'
import EvidenceGraph from './EvidenceGraph.jsx'
import SupportingEvidence from './SupportingEvidence.jsx'

function Evidence({ list }) {
  return (
    <ul className="inv-evidence">
      {list.map((e) => (
        <li key={e.claim_id}>
          <p className="inv-where"><span className="inv-evidence__id">{e.claim_id}</span> {whereText(e)} · {scopeLabel(e.knowledge_scope)}{e.source_available === false ? ' · document since deleted; the quote was kept' : ''}</p>
          <blockquote className="inv-quote">{e.quote}</blockquote>
        </li>
      ))}
    </ul>
  )
}

/** The values a finding compares, side by side, each with the document it came from. */
function IssueStrip({ issue }) {
  if (issue.values.length === 0) return null
  if (issue.same) return <p className="inv-issue"><span className="inv-issue__v">{issue.values[0].text}</span><span className="inv-issue__same">stated in both documents</span></p>
  return (
    <p className="inv-issue">
      {issue.values.map((v, i) => (
        <span key={i} className="inv-issue__cell">{i > 0 ? <span className="inv-issue__vs" aria-label="compared with">vs</span> : null}<span className="inv-issue__v">{v.text}</span>{v.source ? <small>{v.source}</small> : null}</span>
      ))}
    </p>
  )
}

export function FindingCard({ finding, onAsk, claimsById = new Map(), count = 1, compact = false }) {
  const kind = canonicalKind(finding.kind)
  const level = finding.confidence?.level
  const label = finding.label || kindLabel(finding.kind)
  const issue = issueOf(finding, claimsById)
  const { lead, rest } = leadSentences(finding.explanation || finding.summary, 2)
  const compared = finding.claim_ids.map((id) => claimsById.get(id)).filter(Boolean)
  return (
    <article className={`inv-finding inv-finding--${kind}${compact ? ' inv-finding--compact' : ''}`} aria-label={`${label} ${finding.finding_id}`}>
      <header className="inv-finding__head">
        <span className="inv-finding__id">{finding.finding_id}</span>
        <span className={`inv-kind inv-kind--${kind}`}>{label}</span>
        {level ? <span className={`inv-conf inv-conf--${level}`}>{CONFIDENCE_TEXT[level] ?? level}</span> : null}
        {count > 1 ? <span className="inv-tag">{count} similar comparisons</span> : null}
        {finding.is_new ? <span className="inv-tag inv-tag--new">New in {finding.origin.replace('round-', 'follow-up ')}</span> : null}
        {finding.updated_in_round ? <span className="inv-tag inv-tag--changed">Updated in follow-up {finding.updated_in_round}</span> : null}
        {!finding.matrix ? <span className="inv-tag">Proposed by the model</span> : null}
        {finding.cross_collection ? <span className="inv-tag">Spans collections</span> : null}
      </header>
      <h3 className="inv-finding__title">{issue.subject}</h3>
      <IssueStrip issue={issue} />
      <p className="inv-finding__summary">{lead}</p>

      <details className="inv-more">
        <summary><ChevronRight size={14} aria-hidden="true" /><span>View evidence</span></summary>
        <div className="inv-more__body">
          {rest ? <p className="inv-finding__rest">{rest}</p> : null}
          {compared.length > 0 ? (
            <div>
              <h4 className="inv-sub">Compared claims</h4>
              <ul className="inv-compared">{compared.map((c) => <li key={c.claim_id}><span className="inv-evidence__id">{c.claim_id}</span> {c.claim}</li>)}</ul>
            </div>
          ) : null}
          <ComparisonMatrix matrix={finding.matrix} findingId={finding.finding_id} />
          {!finding.matrix ? <Evidence list={finding.evidence} /> : null}
          {finding.corroborating_claim_ids.length > 0 ? <p className="inv-where">Also stated in the same documents by {finding.corroborating_claim_ids.join(', ')}; these were not compared again.</p> : null}
          {finding.missing_context.length > 0 ? (
            <p className="inv-notest"><strong>Not established here:</strong> {finding.missing_context.map((m) => m.label).join(', ')}.</p>
          ) : null}
          {level ? (
            <div className="inv-confidence">
              <h4 className="inv-sub"><span className={`inv-conf inv-conf--${level}`}>{CONFIDENCE_TEXT[level] ?? level}</span> in this classification: how it was worked out</h4>
              <ul>{finding.confidence.basis.map((line, i) => <li key={i}>{line}</li>)}</ul>
            </div>
          ) : null}
          {finding.signals.length > 0 ? (
            <ul className="inv-signals" aria-label="Structural cross-checks">
              {finding.signals.map((s) => <li key={s.code}>{s.text}</li>)}
            </ul>
          ) : null}
          {finding.model_summary ? (
            <p className="inv-model-says"><strong>Model's wording (proposed, not checked):</strong> {finding.model_summary}</p>
          ) : null}
          {finding.history.length > 1 ? (
            <div className="inv-history-mini">
              <h4 className="inv-sub">Earlier conclusions ({finding.history.length - 1} update{finding.history.length === 2 ? '' : 's'})</h4>
              <ol>
                {finding.history.map((h, i) => (
                  <li key={i}><strong>{h.round_no === 0 ? 'Original report' : `Follow-up ${h.round_no}`}:</strong> {h.label}{h.confidence ? ` (${h.confidence} confidence)` : ''}
                    {h.reasons?.length ? <span className="inv-where"> {h.reasons.join(' ')}</span> : null}</li>
                ))}
              </ol>
            </div>
          ) : null}
        </div>
      </details>
      {onAsk ? <div className="inv-finding__foot"><button type="button" className="inv-link" onClick={() => onAsk(finding)}>Ask a follow-up about {finding.finding_id}</button></div> : null}
    </article>
  )
}

/** One issue: its strongest finding as a card, and any findings that state the same issue folded underneath with a count. Nothing is dropped. */
function FindingGroup({ group, claimsById, onAsk }) {
  return (
    <div className="inv-group">
      <FindingCard finding={group.parent} onAsk={onAsk} claimsById={claimsById} count={group.count} />
      {group.related.length > 0 ? (
        <details className="inv-related">
          <summary><ChevronRight size={14} aria-hidden="true" /><span>{group.related.length} related comparison{group.related.length === 1 ? '' : 's'} of the same issue</span></summary>
          <div className="inv-related__body">{group.related.map((f) => <FindingCard key={f.finding_id} finding={f} onAsk={onAsk} claimsById={claimsById} compact />)}</div>
        </details>
      ) : null}
    </div>
  )
}

function Summary({ report }) {
  const sum = summaryOf(report)
  const failure = report.stats?.comparison_failure
  const tiles = [['Passages analysed', sum.passages], ['Claims extracted', sum.claims], ['Key findings', sum.issues], ['Documents', sum.documents]]
  const tally = tallyText(sum.tally)
  return (
    <>
      <div className="inv-sumhead">
        <span className={`inv-status inv-status--${sum.status}`}>{sum.statusText}</span>
        <span className="inv-tag">{MODE_LABEL[report.mode] ?? MODE_LABEL.fast} mode</span>
        <span className="inv-sumhead__where">{report.scopes.map(scopeLabel).join(', ') || 'No collections'}{report.model ? ` · model ${report.model}` : ''}</span>
      </div>
      {failure ? <Banner tone="warn" role="status"><strong>Comparison not completed.</strong> {failure.reason} No finding was invented from it. Ask a follow-up to try again.</Banner> : null}
      <dl className="inv-counts">
        {tiles.map(([label, value]) => <div key={label}><dd>{value ?? 0}</dd><dt>{label}</dt></div>)}
      </dl>
      {sum.headlines.length > 0 ? (
        <div className="inv-keys">
          <p className="inv-lead">{sum.issues} finding{sum.issues === 1 ? '' : 's'} to review{tally ? `: ${tally}` : ''}{sum.agreements ? `. ${sum.agreements} apparent agreement${sum.agreements === 1 ? '' : 's'} also found` : ''}.</p>
          <ul className="inv-keys__list">
            {sum.headlines.map((h) => (
              <li key={h.id}><span className={`inv-kind inv-kind--${h.kind}`}>{h.label}</span> <span><strong>{h.subject}</strong>{h.values.length ? `: ${h.values.join(' vs ')}` : ''}{h.count > 1 ? ` (${h.count} comparisons)` : ''}</span></li>
            ))}
          </ul>
        </div>
      ) : <p className="inv-lead">{sum.status === 'failed' ? 'The comparison did not finish, so there are no findings.' : OUTCOME_TEXT[report.outcome] ?? ''}</p>}
      {report.retrieval ? <p className="inv-where" data-testid="inv-retrieval">{report.mode === 'comprehensive' ? 'Comprehensive' : 'Fast'} mode: {retrievalText(report.retrieval)}</p> : null}
      <p className="inv-note">{report.disclaimer || 'Findings are leads for human review. Only the quoted passages come from the documents.'}</p>
    </>
  )
}

const SECTIONS = [['inv-overview', 'Summary'], ['inv-findings', 'Findings'], ['inv-evidence', 'Evidence Explorer'], ['inv-graph', 'Relationships'], ['inv-missing', 'Not established'], ['inv-rec', 'Recommendations']]

/** The whole report: an executive summary, compact findings that open into their evidence, and the full evidence in a collapsed explorer. */
export default function ReportView({ report, initialSelected = null, onAsk = null }) {
  const { issues, agreements } = splitFindings(report.findings)
  const claimsById = claimIndex(report.claims)
  const findings = [...issues, ...agreements]
  const rejected = report.rejected ?? []
  const unknowns = unknownsOf(findings)
  const issueGroups = groupFindings(issues, claimsById)
  const agreementGroups = groupFindings(agreements, claimsById)
  const passageCount = report.passages?.length || report.claims.length
  const notCompared = report.skipped.length + report.notCompared.length
  return (
    <div className="inv-report">
      <nav className="inv-toc" aria-label="Report sections">
        {SECTIONS.map(([id, label]) => <a key={id} href={`#${id}`}>{label}</a>)}
        <a href="#inv-history">History and follow-ups</a>
      </nav>

      <section aria-labelledby="inv-overview-h" id="inv-overview">
        <h2 className="inv-h" id="inv-overview-h">Summary</h2>
        <Summary report={report} />
      </section>

      <section aria-labelledby="inv-findings-h" id="inv-findings">
        <h2 className="inv-h" id="inv-findings-h">Findings <span className="inv-h__n">{findings.length}</span></h2>
        {findings.length === 0 ? <p className="inv-none">No findings were proposed. This does not show that none exist.</p> : null}
        {issueGroups.map((g) => <FindingGroup key={g.key} group={g} claimsById={claimsById} onAsk={onAsk} />)}
        {agreements.length > 0 ? (
          <details className="inv-agreements" open={issues.length === 0}>
            <summary><ChevronRight size={14} aria-hidden="true" /><span>Apparent agreements ({agreements.length})</span></summary>
            <div className="inv-agreements__body">{agreementGroups.map((g) => <FindingGroup key={g.key} group={g} claimsById={claimsById} onAsk={onAsk} />)}</div>
          </details>
        ) : null}
        {notCompared > 0 ? (
          <details className="inv-notcompared">
            <summary>Not compared ({notCompared})</summary>
            <p className="inv-where">These claims stay in the Evidence Explorer. They were left out of comparisons because they are not about the same kind of rule on the same subject.</p>
            <ul className="inv-list">
              {report.notCompared.map((x, i) => <li key={`n${i}`}>{x.reason}</li>)}
              {report.skipped.map((x, i) => <li key={`s${i}`}>{x.reason}</li>)}
            </ul>
          </details>
        ) : null}
      </section>

      <section aria-labelledby="inv-evidence-h" id="inv-evidence">
        <h2 className="inv-h" id="inv-evidence-h">Evidence Explorer <span className="inv-h__n">{passageCount}</span></h2>
        <details className="inv-explorer">
          <summary><ChevronRight size={14} aria-hidden="true" /><span>Open the retrieved passages, extracted claims and rejected proposals{rejected.length ? ` (${rejected.length} rejected)` : ''}</span></summary>
          <p className="inv-where">Documents first. Open a document to see its passages, and a passage to read its full text. Claims taken from a passage sit under it with their exact quotes, and marked text in the passage is what a claim quotes.</p>
          <SupportingEvidence passages={report.passages ?? []} claims={report.claims} rejected={rejected} />
        </details>
      </section>

      <section aria-labelledby="inv-graph-h" id="inv-graph">
        <h2 className="inv-h" id="inv-graph-h">Evidence relationships</h2>
        <details className="inv-explorer" open={Boolean(initialSelected)}>
          <summary><ChevronRight size={14} aria-hidden="true" /><span>Show how documents, claims and findings connect</span></summary>
          <EvidenceGraph report={report} initialSelected={initialSelected} />
        </details>
      </section>

      <section aria-labelledby="inv-missing-h" id="inv-missing">
        <h2 className="inv-h" id="inv-missing-h">Information not established</h2>
        {unknowns.length === 0 && report.missing.length === 0 ? <p className="inv-none">Nothing was flagged.</p> : null}
        {unknowns.length > 0 ? (
          <ul className="inv-unknowns">
            {unknowns.map((u) => (
              <li key={u.field}><strong>{u.label}</strong><span>{u.detail} <small>{u.findings.join(', ')}</small></span></li>
            ))}
          </ul>
        ) : null}
        {report.missing.length > 0 ? (
          <details className="inv-limits" open={unknowns.length === 0}>
            <summary><ChevronRight size={14} aria-hidden="true" /><span>Limits of this analysis ({report.missing.length})</span></summary>
            <ul className="inv-list">
              {report.missing.map((g, i) => (
                <li key={i}><AlertTriangle size={14} aria-hidden="true" /> {g.text}{g.source === 'model_suggested' ? <em> Suggested by the model; not checked.</em> : null}</li>
              ))}
            </ul>
          </details>
        ) : null}
      </section>

      <section aria-labelledby="inv-rec-h" id="inv-rec">
        <h2 className="inv-h" id="inv-rec-h">Recommendations</h2>
        <ol className="inv-list inv-list--num">
          {groupRecommendations(report.recommendations).map((r, i) => <li key={i}>{r.ids.length ? <strong>{r.ids.join(', ')}: </strong> : null}{r.text}</li>)}
        </ol>
      </section>
    </div>
  )
}

export { kindLabel }
