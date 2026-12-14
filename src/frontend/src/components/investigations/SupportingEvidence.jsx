import { ChevronRight } from 'lucide-react'

import { CLAIM_TYPE_TEXT, evidenceByDocument, REJECT_STAGE_TEXT, supportText, highlightSegments, PASSAGE_STATUS_TEXT, quoteInPassage, scopeLabel } from '../../utils/investigation.js'

const origin = (item) => (item.origin && item.origin !== 'original' ? <span className="inv-tag inv-tag--new">New in {item.origin.replace('round-', 'follow-up ')}</span> : null)

function Claim({ claim, passageText }) {
  const located = !passageText || quoteInPassage(claim.quote, passageText)
  return (
    <li className="inv-claimrow">
      <p className="inv-claimrow__text"><span className="inv-evidence__id">{claim.claim_id}</span> {claim.claim} {origin(claim)}</p>
      {claim.claim_type ? <p className="inv-claimrow__kind"><span className="inv-tag">{CLAIM_TYPE_TEXT[claim.claim_type] ?? 'Statement'}</span>{claim.topic ? <span className="inv-tag">{claim.topic}</span> : null}</p> : null}
      <p className="inv-claimrow__label">Exact quote</p>
      <blockquote className="inv-quote">{claim.quote}</blockquote>
      {claim.source_available === false ? <p className="inv-where">The source document has since been deleted; the quote was kept.</p> : null}
      <p className={`inv-validation ${located ? 'inv-validation--ok' : 'inv-validation--warn'}`}>
        {!passageText ? 'Validated when the report was made: the quote was found word for word in its passage.'
          : located ? 'Validated: this quote appears word for word in the passage above.' : 'Validated when the report was made. It could not be located in the passage text shown here.'}
      </p>
      {supportText(claim) ? <p className="inv-support">{supportText(claim)}{claim.support?.model_reason ? ` Reason given: ${claim.support.model_reason}` : ''} This is a check of wording, not proof that the sentence means what the claim says; read the quote.</p> : null}
    </li>
  )
}

function Rejected({ item }) {
  return (
    <li className="inv-claimrow inv-claimrow--rejected">
      <p className="inv-claimrow__text">“{item.claim || 'No claim text'}”</p>
      {item.proposed_quote ? <><p className="inv-claimrow__label">Quote the model proposed</p><q className="inv-proposed">{item.proposed_quote}</q></> : null}
      <p className="inv-validation inv-validation--bad"><strong>Rejected{item.stage && REJECT_STAGE_TEXT[item.stage] ? ` (${REJECT_STAGE_TEXT[item.stage].toLowerCase()})` : ''}:</strong> {item.reason}{item.model_reason ? ` The model said: ${item.model_reason}` : ''}</p>
    </li>
  )
}

function Passage({ passage, number }) {
  const quotes = passage.claims.map((c) => c.quote)
  const label = `${passage.filename}, passage ${number}`
  return (
    <article className="inv-pass" id={`passage-${passage.chunk_id}`} aria-label={label}>
      <details className="inv-pass__fold" open={passage.claims.length > 0 && passage.claims.length <= 2 ? true : undefined}>
      <summary className="inv-pass__head">
        <ChevronRight size={14} aria-hidden="true" className="inv-chev" />
        <h4>Passage {number}{passage.page_number ? `, page ${passage.page_number}` : ''}</h4>
        {origin(passage)}
        <span className={`inv-chip inv-chip--${passage.status}`}>{PASSAGE_STATUS_TEXT[passage.status] ?? PASSAGE_STATUS_TEXT.not_analysed}</span>
        <span className="inv-pass__meta">{passage.claims.length ? `${passage.claims.length} claim${passage.claims.length === 1 ? '' : 's'}` : ''}{passage.rank ? ` · result ${passage.rank}` : ''}{typeof passage.score === 'number' ? ` · relevance ${passage.score.toFixed(3)}` : ''}</span>
      </summary>
      {passage.text ? (
        <div className="inv-pass__text" tabIndex={0} role="region" aria-label={`Full text of ${label}`}>
          {highlightSegments(passage.text, quotes).map((part, i) => (part.mark ? <mark key={i}>{part.text}</mark> : <span key={i}>{part.text}</span>))}
        </div>
      ) : <p className="inv-none">The text of this passage was not saved and its document is no longer available.</p>}
      {passage.text_source === 'current_document' ? <p className="inv-where">This report was made before passage text was saved, so the text is read from the document as it is now.</p> : null}
      <div className="inv-pass__claims">
        {passage.claims.length > 0 ? <><h5>Claims from this passage</h5><ul>{passage.claims.map((c) => <Claim key={c.claim_id} claim={c} passageText={passage.text} />)}</ul></> : null}
        {passage.rejected.length > 0 ? <><h5>Rejected proposals</h5><ul>{passage.rejected.map((r, i) => <Rejected key={i} item={r} />)}</ul></> : null}
        {passage.claims.length === 0 && passage.rejected.length === 0 ? <p className="inv-none">{passage.status === 'claims_confirmed' ? '' : 'No claim was taken from this passage.'}</p> : null}
      </div>
      </details>
    </article>
  )
}

/**
 * The retrieved passages, grouped by source document and shown in full. Nothing is collapsed: the source text comes first, and the
 * claims taken from it sit underneath in their own block, each with its exact quote and whether the quote was validated.
 */
export default function SupportingEvidence({ passages, claims, rejected }) {
  const docs = evidenceByDocument({ passages, claims, rejected })
  if (docs.length === 0) return <p className="inv-none">No passages were retrieved, so there is no evidence to show.</p>
  return (
    <div className="inv-evidence-docs">
      {docs.map((d) => (
        <section key={d.documentId} className="inv-doc" aria-labelledby={`doc-${d.documentId}`}>
          <details className="inv-doc__fold">
          <summary className="inv-doc__head">
            <ChevronRight size={14} aria-hidden="true" className="inv-chev" />
            <h3 className="inv-doc__name" id={`doc-${d.documentId}`}>{d.filename}</h3>
            <span className="inv-chip inv-chip--scope">{scopeLabel(d.scope)}</span>
            <span className="inv-doc__counts">{d.counts.passages} passage{d.counts.passages === 1 ? '' : 's'} · {d.counts.claims} claim{d.counts.claims === 1 ? '' : 's'}{d.counts.rejected ? ` · ${d.counts.rejected} rejected` : ''}</span>
          </summary>
          <div className="inv-doc__body">
          {d.passages.map((p, i) => <Passage key={p.chunk_id} passage={p} number={i + 1} />)}
          {d.loose.length > 0 || d.looseRejected.length > 0 ? (
            <div className="inv-pass inv-pass--loose">
              <p className="inv-where">The passage text for these items was not saved. Their quotes are kept.</p>
              <ul>{d.loose.map((c) => <Claim key={c.claim_id} claim={c} passageText={null} />)}{d.looseRejected.map((r, i) => <Rejected key={i} item={r} />)}</ul>
            </div>
          ) : null}
          </div>
          </details>
        </section>
      ))}
    </div>
  )
}
