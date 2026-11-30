import { formatScore, scoreFraction } from '../../utils/format.js'

/** Shows a similarity score as a thin bar plus the number. Score is cosine similarity, not a probability. */
export default function RelevanceMeter({ score, compact = false }) {
  if (score === null) return <span className="meter meter--none">no score</span>
  return (
    <span
      className={`meter ${compact ? 'meter--compact' : ''}`}
      title={`Relevance ${formatScore(score)}: cosine similarity between your question and this passage`}
    >
      <span className="meter__track" aria-hidden="true">
        <span className="meter__fill" style={{ width: `${Math.round(scoreFraction(score) * 100)}%` }} />
      </span>
      <span className="meter__value mono">{formatScore(score)}</span>
      <span className="sr-only">relevance</span>
    </span>
  )
}
