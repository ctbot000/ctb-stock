import { createChart, LineSeries, LineType, PriceScaleMode } from 'lightweight-charts'
import { useEffect, useRef, useState } from 'react'
import { day as dayText, fullDay } from '../format'
import { Scroll } from './bits'
import { chartOptions, coloursOf, dayOf, type Token, useColourScheme } from './chart'

export interface Line {
  name: string
  values: number[]
  colour: Token
}

interface Props {
  days: string[]
  lines: Line[]
  show: (value: number) => string
  /** For what grows by percentages: equal steps are equal ratios. */
  ratio?: boolean
  table: string
}

/** One line or a few over time, with their values on the day pointed at. */
export function LineChart({ days, lines, show, ratio = false, table }: Props) {
  const box = useRef<HTMLDivElement>(null)
  const scheme = useColourScheme()
  const [hovered, setHovered] = useState<string | null>(null)
  const [open, setOpen] = useState(false)

  useEffect(() => {
    const colours = coloursOf(box.current!)
    const options = chartOptions(colours)
    const chart = createChart(box.current!, {
      ...options,
      localization: { locale: 'en-US', priceFormatter: show },
      rightPriceScale: { ...options.rightPriceScale, mode: ratio ? PriceScaleMode.Logarithmic : PriceScaleMode.Normal },
    })
    for (const line of lines) {
      chart
        .addSeries(LineSeries, {
          color: colours[line.colour],
          lineWidth: 2,
          lineType: LineType.Simple,
          priceLineVisible: false,
          lastValueVisible: false,
        })
        .setData(line.values.map((value, index) => ({ time: days[index]!, value })))
    }
    // Some room on the right, for the label of the last day.
    chart.timeScale().setVisibleLogicalRange({ from: 0, to: (days.length - 1) * 1.03 })
    chart.subscribeCrosshairMove(({ time }) => setHovered(dayOf(time)))
    return () => chart.remove()
  }, [scheme, days, lines, show, ratio])

  const found = hovered ? days.indexOf(hovered) : -1
  const at = found < 0 ? days.length - 1 : found
  return (
    <figure className="line-chart">
      <p className="readout">
        <b>{fullDay(days[at]!)}</b>
        {lines.map((line) => (
          <span key={line.name}>
            {lines.length > 1 && <i className="stroke" style={{ background: `var(--${line.colour})` }} aria-hidden="true" />}
            {lines.length > 1 && `${line.name} `}
            <strong>{show(line.values[at]!)}</strong>
          </span>
        ))}
      </p>
      <div className="chart" ref={box} />
      <figcaption>
        <details onToggle={(event) => setOpen(event.currentTarget.open)}>
          <summary>{table}</summary>
          {open && (
            <Scroll>
              <table>
                <thead>
                  <tr>
                    <th scope="col">Day</th>
                    {lines.map((line) => (
                      <th scope="col" key={line.name}>
                        {line.name}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {days
                    .map((day, index) => (
                      <tr key={day}>
                        <th scope="row">{dayText(day, { year: 'numeric' })}</th>
                        {lines.map((line) => (
                          <td key={line.name}>{show(line.values[index]!)}</td>
                        ))}
                      </tr>
                    ))
                    .toReversed()}
                </tbody>
              </table>
            </Scroll>
          )}
        </details>
      </figcaption>
    </figure>
  )
}
