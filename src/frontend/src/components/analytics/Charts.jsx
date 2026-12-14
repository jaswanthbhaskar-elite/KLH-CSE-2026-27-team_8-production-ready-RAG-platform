import { barPercent, dailyBars, dayLabel, donutArcs, formatPercent, maxOf } from '../../utils/analytics.js'

/** Horizontal bars with the number beside each label. `items`: [{ label, value, hint? }]. */
export function BarList({ items, tone = 'accent', empty = 'Nothing to show yet.', unit = '' }) {
  if (!items || items.length === 0) return <p className="chart-empty">{empty}</p>
  const peak = maxOf(items.map((i) => i.value))
  return (
    <ul className="barlist">
      {items.map((item) => (
        <li key={item.label} className="barlist__row">
          <span className="barlist__label" title={item.hint ?? item.label}>
            {item.label}
          </span>
          <span className="barlist__track" aria-hidden="true">
            <span className={`barlist__fill barlist__fill--${tone}`} style={{ width: `${barPercent(item.value, peak)}%` }} />
          </span>
          <span className="barlist__value">
            {item.value}
            {unit}
          </span>
        </li>
      ))}
    </ul>
  )
}

const SEGMENT_CLASS = { answered: 'answered', needs_review: 'review', refused: 'refused' }
const SEGMENT_NAME = { answered: 'Answered', needs_review: 'Needs review', refused: 'Refused' }

/**
 * Stacked daily bars (SVG). Days before collection began are drawn as an empty hatched slot and read
 * "not collected" to assistive technology; they are never drawn as zero.
 */
export function DailyChart({ daily, height = 120 }) {
  const bars = dailyBars(daily, height)
  const width = 100 / Math.max(bars.length, 1)
  const label = bars.map((b) => (b.unknown ? `${dayLabel(b.date)}: not collected` : `${dayLabel(b.date)}: ${b.total}`)).join('; ')
  return (
    <figure className="daily">
      <svg className="daily__svg" viewBox={`0 0 100 ${height + 2}`} preserveAspectRatio="none" role="img" aria-label={`Queries per day. ${label}`}>
        <defs>
          <pattern id="hatch" width="2" height="2" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <line x1="0" y1="0" x2="0" y2="2" className="daily__hatch" />
          </pattern>
        </defs>
        {bars.map((bar, index) => {
          const x = index * width + width * 0.14
          const w = width * 0.72
          if (bar.unknown) {
            return (
              <rect key={bar.date} x={x} y={height - 18} width={w} height={18} fill="url(#hatch)" className="daily__unknown">
                <title>{`${dayLabel(bar.date)}: not collected`}</title>
              </rect>
            )
          }
          let y = height
          return (
            <g key={bar.date}>
              <title>{`${dayLabel(bar.date)}: ${bar.total} ${bar.total === 1 ? 'query' : 'queries'}`}</title>
              <rect x={x} y={0} width={w} height={height} className="daily__slot" />
              {bar.segments.map((segment) => {
                if (segment.height <= 0) return null
                y -= segment.height
                return <rect key={segment.key} x={x} y={y} width={w} height={segment.height} className={`daily__seg daily__seg--${SEGMENT_CLASS[segment.key]}`} />
              })}
            </g>
          )
        })}
      </svg>
      <div className="daily__axis" aria-hidden="true">
        <span>{bars.length ? dayLabel(bars[0].date) : ''}</span>
        <span>{bars.length ? dayLabel(bars[bars.length - 1].date) : ''}</span>
      </div>
      <figcaption className="legend">
        {['answered', 'needs_review', 'refused'].map((key) => (
          <span key={key} className="legend__item">
            <i className={`legend__swatch legend__swatch--${SEGMENT_CLASS[key]}`} aria-hidden="true" />
            {SEGMENT_NAME[key]}
          </span>
        ))}
        <span className="legend__item">
          <i className="legend__swatch legend__swatch--unknown" aria-hidden="true" />
          Not collected
        </span>
      </figcaption>
    </figure>
  )
}

/** Ring split into parts with a centre figure. `items`: [{ label, value, tone }]. */
export function Donut({ items, centre, caption }) {
  const arcs = donutArcs(items)
  if (arcs.length === 0) return <p className="chart-empty">{caption ?? 'Nothing to show yet.'}</p>
  return (
    <div className="donut">
      <svg viewBox="0 0 100 100" className="donut__svg" role="img" aria-label={arcs.map((a) => `${a.label}: ${a.value}`).join('; ')}>
        <circle cx="50" cy="50" r="42" className="donut__bg" />
        {arcs.map((arc) => (
          <circle key={arc.label} cx="50" cy="50" r="42" className={`donut__arc donut__arc--${arc.tone}`} strokeDasharray={arc.dash} strokeDashoffset={arc.offset} transform="rotate(-90 50 50)">
            <title>{`${arc.label}: ${arc.value} (${formatPercent(arc.fraction)})`}</title>
          </circle>
        ))}
        <text x="50" y="50" className="donut__centre" textAnchor="middle" dominantBaseline="central">
          {centre}
        </text>
      </svg>
      <ul className="legend legend--col">
        {arcs.map((arc) => (
          <li key={arc.label} className="legend__item">
            <i className={`legend__swatch legend__swatch--${arc.tone}`} aria-hidden="true" />
            {arc.label}
            <span className="legend__num">{arc.value}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

/**
 * One wide bar split into outcomes, with each part's count and share underneath. Shares are computed from the
 * real counts. With no queries there is nothing to split, so the caption is shown instead.
 */
export function Spectrum({ items, caption }) {
  const total = items.reduce((sum, item) => sum + (item.value > 0 ? item.value : 0), 0)
  if (total <= 0) return <p className="chart-empty">{caption ?? 'Nothing to show yet.'}</p>
  return (
    <div className="spectrum">
      <div className="spectrum__bar" role="img" aria-label={items.map((i) => `${i.label}: ${i.value}`).join('; ')}>
        {items.filter((i) => i.value > 0).map((item) => (
          <span key={item.label} className={`spectrum__seg spectrum__seg--${item.tone}`} style={{ flexGrow: item.value }} title={`${item.label}: ${item.value} (${formatPercent(item.value / total)})`} />
        ))}
      </div>
      <ul className="spectrum__legend">
        {items.map((item) => (
          <li key={item.label} className="spectrum__item">
            <i className={`legend__swatch legend__swatch--${item.tone}`} aria-hidden="true" />
            <span className="spectrum__name">{item.label}</span>
            <strong className="spectrum__n">{item.value}</strong>
            <span className="spectrum__pct">{formatPercent(item.value / total)}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}
