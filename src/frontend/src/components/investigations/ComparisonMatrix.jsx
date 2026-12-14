import { RELATION_TEXT, scopeLabel, whereText } from '../../utils/investigation.js'

/**
 * The two claims side by side, one row per condition. A cell is shown only if its text was found in the quoted passage
 * (or marked as taken from another passage of the same document). "Not stated" means the passage does not say.
 */
export default function ComparisonMatrix({ matrix, findingId }) {
  if (!matrix || matrix.columns.length < 2) return null
  return (
    <div className="inv-matrix" role="region" aria-label={`Side-by-side comparison for ${findingId}`} tabIndex={0}>
      <table>
        <caption className="sr-only">Comparison of {matrix.columns.map((c) => c.claim_id).join(' and ')}</caption>
        <thead>
          <tr>
            <th scope="col">Condition</th>
            {matrix.columns.map((c) => (
              <th scope="col" key={c.claim_id}>
                <span className="inv-matrix__id">{c.claim_id}</span> {whereText(c)}
                <small>{scopeLabel(c.knowledge_scope)}{c.uploaded_on ? ` · uploaded ${c.uploaded_on}` : ''}</small>
              </th>
            ))}
            <th scope="col">Comparison</th>
          </tr>
        </thead>
        <tbody>
          {matrix.rows.filter((row) => row.cells.some(Boolean)).map((row) => (
            <tr key={row.field} className={`inv-matrix__row inv-matrix__row--${row.relation}`}>
              <th scope="row">{row.label}</th>
              {row.cells.map((cell, i) => (
                <td key={i}>
                  {cell ? (
                    <>
                      <span>{cell.text}</span>
                      {cell.generic ? <small className="inv-matrix__from">general mention only; no specific one is named</small> : null}
                      {cell.supplemented_from ? <small className="inv-matrix__from">from another passage of the same document ({cell.supplemented_from}); not confirmed to apply to this claim</small> : null}
                    </>
                  ) : <span className="inv-matrix__none">Not stated in the passage</span>}
                </td>
              ))}
              <td><span className={`inv-rel inv-rel--${row.relation}`}>{RELATION_TEXT[row.relation] ?? row.relation}</span></td>
            </tr>
          ))}
          <tr className="inv-matrix__quotes">
            <th scope="row">Exact quotation</th>
            {matrix.columns.map((c) => <td key={c.claim_id}><blockquote className="inv-quote">{c.quote}</blockquote></td>)}
            <td />
          </tr>
        </tbody>
      </table>
      
    </div>
  )
}
