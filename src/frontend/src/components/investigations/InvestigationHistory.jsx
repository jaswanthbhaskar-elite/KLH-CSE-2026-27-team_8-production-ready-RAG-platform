import { PASSAGE_STATUS_TEXT, ROUND_KIND_TEXT, ROUND_OUTCOME_TEXT, scopeLabel } from '../../utils/investigation.js'

function When({ at }) {
  if (!at) return null
  const date = new Date(at)
  return Number.isNaN(date.getTime()) ? null : <time dateTime={at}>{date.toLocaleString()}</time>
}

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`

/**
 * One entry per follow-up, below the original report, which is never edited. An entry says what was asked and what came of it. The
 * full passages, quoted claims and rejected proposals of every round are in Supporting evidence (tagged with the round), and each
 * passage here links to its full text.
 */
export default function InvestigationHistory({ report, rounds }) {
  return (
    <ol className="inv-timeline" aria-label="Investigation history">
      <li className="inv-timeline__item">
        <h4>Original report</h4>
        <p className="inv-where"><When at={report.generatedAt} /> · {report.scopes.map(scopeLabel).join(', ')} · {plural(report.claims.length, 'claim')}. Kept exactly as first made.</p>
      </li>
      {rounds.map((r) => {
        const rejected = r.rejected ?? []
        return (
          <li key={r.roundNo} className={`inv-timeline__item inv-timeline__item--${r.outcome}`}>
            <h4>Follow-up {r.roundNo}: {ROUND_KIND_TEXT[r.kind] ?? 'Follow-up'}</h4>
            <p className="inv-where"><When at={r.createdAt} /> · {r.scopes.map(scopeLabel).join(', ')}{r.findingId ? ` · about ${r.findingId}` : ''}{r.focus ? ` · looking for ${r.focus}` : ''}</p>
            <p className="inv-asked"><strong>Asked:</strong> {r.question}</p>
            <p className={`inv-outcome inv-outcome--${r.outcome}`}>{ROUND_OUTCOME_TEXT[r.outcome] ?? r.explanation}</p>
            {r.error ? <p className="inv-where" role="note">Model error: {r.error.reason}</p> : null}
            <p className="inv-where">
              {plural(r.passages.length, 'new passage')} · {plural(r.claims.length, 'validated claim')} · {plural(rejected.length, 'rejected proposal')}
              {r.alreadyKnown ? ` · ${r.alreadyKnown} already known, not repeated` : ''}
            </p>
            {r.passages.length > 0 ? (
              <ul className="inv-passlinks" aria-label={`Passages retrieved in follow-up ${r.roundNo}`}>
                {r.passages.map((p) => (
                  <li key={p.chunk_id}>
                    <a href={`#passage-${p.chunk_id}`}>{p.filename}{p.page_number ? `, page ${p.page_number}` : ''}</a>
                    <span className="inv-where"> · {scopeLabel(p.knowledge_scope)} · {PASSAGE_STATUS_TEXT[p.analysis_status] ?? PASSAGE_STATUS_TEXT.not_analysed}</span>
                  </li>
                ))}
              </ul>
            ) : null}
            {r.newFindings.length > 0 ? <p className="inv-where">New finding{r.newFindings.length === 1 ? '' : 's'}: {r.newFindings.map((f) => `${f.finding_id} ${f.label}`).join('; ')}</p> : null}
            {r.changes.length > 0 ? (
              <div className="inv-changes">
                <strong>Conclusions that changed</strong>
                <ul>
                  {r.changes.map((c) => (
                    <li key={c.finding_id}>
                      <b>{c.finding_id}:</b> {c.from.label} ({c.from.confidence}) <span aria-label="became">→</span> {c.to.label} ({c.to.confidence})
                      <span className="inv-where"> {c.why}</span>
                    </li>
                  ))}
                </ul>
              </div>
            ) : r.claims.length > 0 ? <p className="inv-where">No earlier conclusion changed.</p> : null}
          </li>
        )
      })}
    </ol>
  )
}
