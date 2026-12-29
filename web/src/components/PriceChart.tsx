import { CandlestickSeries, createChart, HistogramSeries, type IChartApi, type ISeriesApi } from 'lightweight-charts'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { Bar, Forecast, Market, Stock } from '../api'
import { compact, day, dayIn, decimals, fullDay, price } from '../format'
import { Change, Choice, Scroll } from './bits'
import { chartOptions, coloursOf, dayOf, faded, useColourScheme } from './chart'
import { Fan } from './fan'

const RANGES = [
  ['21', '1M'],
  ['63', '3M'],
  ['250', '1Y'],
  ['1250', '5Y'],
  ['9999', '10Y'],
] as const
type Range = (typeof RANGES)[number][0]

interface Drawn {
  chart: IChartApi
  candles: ISeriesApi<'Candlestick'>
  volumes: ISeriesApi<'Histogram'> | null
  fan: ISeriesApi<'Custom'>
  colours: ReturnType<typeof coloursOf>
}

interface Props {
  stock: Stock
  market: Market
  finished: Bar[]
  forecast: Forecast | undefined
}

/** Past days as candles, and the forecast going on from them. */
export function PriceChart({ stock, market, finished, forecast }: Props) {
  const box = useRef<HTMLDivElement>(null)
  const scheme = useColourScheme()
  const [drawn, setDrawn] = useState<Drawn | null>(null)
  const [range, setRange] = useState<Range>('63')
  const [hovered, setHovered] = useState<string | null>(null)
  const { kind, currency } = stock
  const places = kind === 'index' ? 2 : decimals(currency)
  const bars = useWithToday(finished, stock, market)

  useEffect(() => {
    const colours = coloursOf(box.current!)
    const chart = createChart(box.current!, chartOptions(colours))
    const priceFormat = {
      type: 'custom',
      formatter: (value: number) =>
        value.toLocaleString('en-US', { minimumFractionDigits: places, maximumFractionDigits: places }),
      minMove: 10 ** -places,
    } as const
    // First, so that it lies under the candles.
    const fan = chart.addCustomSeries(new Fan(), { color: colours.forecast, priceFormat })
    const candles = chart.addSeries(CandlestickSeries, {
      upColor: colours.up,
      wickUpColor: colours.up,
      downColor: colours.down,
      wickDownColor: colours.down,
      borderVisible: false,
      priceLineVisible: false,
      priceFormat,
    })
    // The volumes of an index say little.
    const volumes =
      kind === 'index'
        ? null
        : chart.addSeries(
            HistogramSeries,
            {
              color: faded(colours['ink-2'], 0.45),
              priceFormat: { type: 'custom', formatter: compact, minMove: 1 },
              priceLineVisible: false,
              lastValueVisible: false,
            },
            1,
          )
    if (volumes) {
      chart.panes()[0]!.setStretchFactor(5)
      chart.panes()[1]!.setStretchFactor(1)
      volumes.priceScale().applyOptions({ scaleMargins: { top: 0.15, bottom: 0 } })
    }
    chart.subscribeCrosshairMove(({ time }) => setHovered(dayOf(time)))
    setDrawn({ chart, candles, volumes, fan, colours })
    return () => {
      setDrawn(null)
      chart.remove()
    }
  }, [scheme, kind, places])

  useEffect(() => {
    if (!drawn) return
    drawn.candles.setData(bars.map(({ day, open, high, low, close }) => ({ time: day, open, high, low, close })))
    drawn.volumes?.setData(bars.map(({ day, volume }) => ({ time: day, value: volume })))
    drawn.fan.setData(forecast?.path.map(({ day, prices }) => ({ time: day, prices })) ?? [])
  }, [drawn, bars, forecast])

  const days = useMemo(
    () => [...new Set([...bars.map((bar) => bar.day), ...(forecast?.path.map((point) => point.day) ?? [])])],
    [bars, forecast],
  )
  const ahead = days.length - bars.length
  useEffect(() => {
    if (!drawn || !bars.length) return
    const from = Math.max(bars.length - Number(range), 0) - 0.5
    drawn.chart.timeScale().setVisibleLogicalRange({ from, to: bars.length + ahead - 0.5 })
  }, [drawn, range, bars.length, ahead])

  return (
    <figure className="price-chart">
      <div className="chart-head">
        <Readout stock={stock} bars={bars} forecast={forecast} day={hovered} />
        <Choice label="How far back" name="range" options={RANGES} value={range} onChange={setRange} className="small" />
      </div>
      <div className="chart tall" ref={box} />
      <figcaption>
        {forecast && (
          <span className="key">
            <span className="band half" aria-hidden="true" />
            <span className="band most" aria-hidden="true" />
            <span className="band nearly" aria-hidden="true" />
            The forecast: where it should close 50%, 80% and 95% of the time
          </span>
        )}
        <PriceTable stock={stock} bars={bars} />
      </figcaption>
    </figure>
  )
}

/** The finished days, and the one going on now. */
function useWithToday(finished: Bar[], { quote }: Stock, { timezone }: Market): Bar[] {
  return useMemo(() => {
    const last = finished.at(-1)
    if (!quote || !last) return finished
    const today = dayIn(timezone, quote.traded_at)
    if (today <= last.day) return finished
    const { open, high, low, price: close, volume } = quote
    return [...finished, { day: today, open, high: Math.max(high, close), low: Math.min(low, close), close, volume }]
  }, [finished, quote, timezone])
}

/** The numbers of the day pointed at, or of the latest. */
function Readout({ stock, bars, forecast, day: hovered }: { stock: Stock; bars: Bar[]; forecast: Forecast | undefined; day: string | null }) {
  const at = hovered ? bars.findLastIndex((bar) => bar.day === hovered) : bars.length - 1
  const [bar, before] = [bars[at], bars[at - 1]]
  const point = hovered ? forecast?.path.slice(1).find((point) => point.day === hovered) : undefined
  const show = (value: number) => price(value, stock)
  return (
    <p className="readout">
      <b>{fullDay(hovered ?? bar?.day ?? '1970-01-01')}</b>
      {bar && (
        <>
          <span>Open {show(bar.open)}</span>
          <span>High {show(bar.high)}</span>
          <span>Low {show(bar.low)}</span>
          <span>
            Close {show(bar.close)} {before && <Change ratio={bar.close / before.close - 1} />}
          </span>
          {stock.kind === 'stock' && <span>Volume {compact(bar.volume)}</span>}
        </>
      )}
      {point && (
        <span>
          Forecast {show(point.prices[1]!)} to {show(point.prices[5]!)}, 8 times in 10
        </span>
      )}
    </p>
  )
}

function PriceTable({ stock, bars }: { stock: Stock; bars: Bar[] }) {
  const [open, setOpen] = useState(false)
  const show = (value: number) => price(value, stock)
  return (
    <details onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>Prices as a table</summary>
      {open && (
        <Scroll>
          <table>
            <caption className="hidden">The last 60 trading days, latest first</caption>
            <thead>
              <tr>
                <th scope="col">Day</th>
                <th scope="col">Open</th>
                <th scope="col">High</th>
                <th scope="col">Low</th>
                <th scope="col">Close</th>
                <th scope="col">Volume</th>
              </tr>
            </thead>
            <tbody>
              {bars
                .slice(-60)
                .toReversed()
                .map((bar) => (
                  <tr key={bar.day}>
                    <th scope="row">{day(bar.day)}</th>
                    <td>{show(bar.open)}</td>
                    <td>{show(bar.high)}</td>
                    <td>{show(bar.low)}</td>
                    <td>{show(bar.close)}</td>
                    <td>{compact(bar.volume)}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </Scroll>
      )}
    </details>
  )
}
