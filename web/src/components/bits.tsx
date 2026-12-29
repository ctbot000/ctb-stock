import type { ReactNode } from 'react'
import type { Market, Verdict } from '../api'
import { moment, percentChange } from '../format'

/** A change since the last close. Red is up and blue is down, as on Korean screens; the sign says so too. */
export function Change({ ratio, amount }: { ratio: number; amount?: string }) {
  const way = ratio > 0 ? 'up' : ratio < 0 ? 'down' : 'flat'
  return (
    <span className={`change ${way}`}>
      {amount && <>{amount} </>}
      {amount ? `(${percentChange(ratio)})` : percentChange(ratio)}
    </span>
  )
}

export function MarketHours({ market }: { market: Market }) {
  if (!market.changes_at) return <span className="hours open">Open at all hours</span>
  const when = moment(market.changes_at)
  return market.open ? (
    <span className="hours open">Open, closes {when}</span>
  ) : (
    <span className="hours">Closed, opens {when}</span>
  )
}

const VERDICTS: Record<Verdict, [string, string]> = {
  better: ['✓', 'Better'],
  same: ['=', 'No better'],
  worse: ['✕', 'Worse'],
}

export function VerdictMark({ verdict }: { verdict: Verdict }) {
  const [mark, word] = VERDICTS[verdict]
  return (
    <span className={`verdict ${verdict}`}>
      <span aria-hidden="true">{mark}</span> {word}
    </span>
  )
}

/** The closes of about a month, without axes: the shape is what matters. */
export function Sparkline({ closes }: { closes: number[] }) {
  if (closes.length < 2) return null
  const [low, high] = [Math.min(...closes), Math.max(...closes)]
  const [width, height, margin] = [104, 30, 4]
  const points = closes.map((close, index) => [
    margin + (index / (closes.length - 1)) * (width - 2 * margin),
    height - margin - ((close - low) / (high - low || 1)) * (height - 2 * margin),
  ])
  const last = points.at(-1)!
  return (
    <svg className="spark" viewBox={`0 0 ${width} ${height}`} width={width} height={height} aria-hidden="true">
      <polyline points={points.map((point) => point.map((x) => x.toFixed(1)).join(',')).join(' ')} />
      <circle cx={last[0]} cy={last[1]} r="2.5" />
    </svg>
  )
}

/** For a table that can be wider than the page, or longer than there is room for. */
export function Scroll({ children }: { children: ReactNode }) {
  return (
    // Can be focused, so that the keyboard can scroll it too.
    <div className="scroll" tabIndex={0}>
      {children}
    </div>
  )
}

/** One choice of a few, in a row. */
export function Choice<T extends string>({
  label,
  name,
  options,
  value,
  onChange,
  className = '',
}: {
  label: string
  name: string
  options: readonly (readonly [T, ReactNode])[]
  value: T
  onChange: (value: T) => void
  className?: string
}) {
  return (
    <fieldset className={`choice ${className}`}>
      <legend className="hidden">{label}</legend>
      {options.map(([option, text]) => (
        <label key={option} data-option={option}>
          <input type="radio" name={name} value={option} checked={option === value} onChange={() => onChange(option)} />
          <span>{text}</span>
        </label>
      ))}
    </fieldset>
  )
}

export function Loading({ what }: { what: string }) {
  return (
    <p className="loading" role="status">
      Loading {what}…
    </p>
  )
}
