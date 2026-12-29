import { useMemo } from 'react'
import type { Forecast, Horizon, Stock } from '../api'
import { count, day, fullDay, money, percent, percentChange, price } from '../format'
import { Scroll, VerdictMark } from './bits'
import { LineChart } from './LineChart'

const SPANS: Record<number, string> = { 1: 'Next day', 5: 'A week', 20: 'A month' }

/** The forecasts in numbers, and how far to trust them. */
export function ForecastPanel({ stock, forecast }: { stock: Stock; forecast: Forecast }) {
  return (
    <>
      <section aria-labelledby="closing">
        <h2 id="closing">Where it may close</h2>
        <Scroll>
          <table className="horizons">
            <thead>
              <tr>
                <th scope="col">Closing</th>
                <th scope="col">Likely range, 8 times in 10</th>
                <th scope="col">Middle</th>
                <th scope="col">Chance of a rise</th>
              </tr>
            </thead>
            <tbody>
              {forecast.horizons.map((horizon) => (
                <tr key={horizon.days}>
                  <th scope="row">
                    {SPANS[horizon.days]} <small>{day(horizon.day)}</small>
                  </th>
                  <td>
                    {price(horizon.low, stock)} to {price(horizon.high, stock)}
                  </td>
                  <td>{price(horizon.price, stock)}</td>
                  <td>{percent(horizon.up, 0)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Scroll>
        <p className="note">
          <Basis stock={stock} forecast={forecast} />
        </p>
      </section>
      <Track horizons={forecast.horizons} />
      {forecast.simulation && <Simulation stock={stock} simulation={forecast.simulation} />}
      <Live stock={stock} forecast={forecast} />
    </>
  )
}

const ABROAD: Record<string, string> = { SPX: 'the US market (S&P 500)', KOSPI: 'the Korean market (KOSPI)' }

function Basis({ stock, forecast: { as_of, price: from, abroad } }: { stock: Stock; forecast: Forecast }) {
  const where = ABROAD[abroad.symbol] ?? abroad.symbol
  const moved = abroad.move && `${abroad.move > 0 ? 'rose' : 'fell'} ${percent(Math.abs(abroad.move), 2)}`
  return (
    <>
      It goes by the close of {price(from, stock)} on {day(as_of)}, how much the stock has been moving, and {where},
      which {moved || 'has not moved'} since {stock.market === 'KRX' ? 'Seoul' : 'New York'} last opened.
      {abroad.awaited && ` The session there on ${day(abroad.awaited)} will be added before the next opening.`}
    </>
  )
}

/** How forecasts of past days did, next to what takes no skill. */
function Track({ horizons }: { horizons: Horizon[] }) {
  const tested = horizons.filter((horizon) => horizon.record)
  if (!tested.length)
    return (
      <section aria-labelledby="track">
        <h2 id="track">How far to trust it</h2>
        <p>It has too little of a past to test forecasts on.</p>
      </section>
    )
  const each = (cell: (record: NonNullable<Horizon['record']>) => React.ReactNode) =>
    tested.map(({ days, record }) => <td key={days}>{cell(record!)}</td>)
  return (
    <section aria-labelledby="track">
      <h2 id="track">How far to trust it</h2>
      <p>
        The same method forecast {count(tested[0]!.record!.tests)} past days, each from the days before it only. This is
        how it did, next to what takes no skill at all.
      </p>
      <Scroll>
        <table className="track">
          <thead>
            <tr>
              <td />
              {tested.map(({ days }) => (
                <th scope="col" key={days}>
                  {SPANS[days]}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            <tr>
              <th scope="row">
                Range <small>next to one that never widens or narrows</small>
              </th>
              {each(({ range }) => (
                <>
                  <VerdictMark verdict={range.verdict} />
                  <span>Held {percent(range.held)} of the time, for a goal of 80%</span>
                </>
              ))}
            </tr>
            <tr>
              <th scope="row">
                Direction <small>next to always saying the more usual one</small>
              </th>
              {each(({ direction }) => (
                <>
                  <VerdictMark verdict={direction.verdict} />
                  <span>
                    Right {percent(direction.right)} of the time; always “{direction.usual_is_up ? 'up' : 'down'}”{' '}
                    {percent(direction.usual)}
                  </span>
                </>
              ))}
            </tr>
            <tr>
              <th scope="row">
                Price <small>next to saying it will not change</small>
              </th>
              {each((record) => (
                <>
                  <VerdictMark verdict={record.price.verdict} />
                  <span>
                    Off by {percent(record.price.error, 2)}; “no change” by {percent(record.price.unchanged, 2)}
                  </span>
                </>
              ))}
            </tr>
          </tbody>
        </table>
      </Scroll>
    </section>
  )
}

function Simulation({ stock, simulation }: { stock: Stock; simulation: NonNullable<Forecast['simulation']> }) {
  const stake = stock.currency === 'KRW' ? 1_000_000 : 1_000
  const { days, traded, kept } = simulation
  const lines = useMemo(
    () => [
      { name: 'Traded', values: traded.map((worth) => worth * stake), colour: 'forecast' as const },
      { name: 'Held', values: kept.map((worth) => worth * stake), colour: 'quiet' as const },
    ],
    [traded, kept, stake],
  )
  const show = useMemo(() => (value: number) => money(Math.round(value), stock.currency).replace(/\.00$/, ''), [stock.currency])
  return (
    <section aria-labelledby="simulation">
      <h2 id="simulation">If you had traded on it</h2>
      <p>
        {show(stake)} put in on {fullDay(days[0]!)}, held on days forecast to close higher and taken out before the
        others, would have become <strong>{show(traded.at(-1)! * stake)}</strong> after fees and taxes. Just holding on
        would have made it <strong>{show(kept.at(-1)! * stake)}</strong>.
      </p>
      <LineChart days={days} lines={lines} show={show} ratio table="Both as a table" />
      <p className="note">
        It took {count(simulation.trades_a_year)} trades a year, each at the opening price. By then the news from abroad is
        in the price, so being right about the close does not mean there is something to gain. At worst, trading was down{' '}
        {percent(simulation.traded_worst_fall, 0)} from its peak, and holding {percent(simulation.kept_worst_fall, 0)}.
      </p>
    </section>
  )
}

function Live({ stock, forecast: { live } }: { stock: Stock; forecast: Forecast }) {
  return (
    <section aria-labelledby="live">
      <h2 id="live">Forecasts issued here</h2>
      <p>
        Each next-day forecast is kept as it stood when its day began, and scored once the day is over.
        {!live.length && ' There is none to score yet.'}
      </p>
      {live.length > 0 && (
        <Scroll>
          <table>
            <caption>
              {live.filter((result) => result.held).length} of {live.length} closed in the likely range
            </caption>
            <thead>
              <tr>
                <th scope="col">Day</th>
                <th scope="col">Likely range</th>
                <th scope="col">Closed at</th>
                <th scope="col">In range</th>
                <th scope="col">Direction</th>
              </tr>
            </thead>
            <tbody>
              {live.slice(0, 60).map((result) => (
                <tr key={result.day}>
                  <th scope="row">{day(result.day)}</th>
                  <td>
                    {price(result.low, stock)} to {price(result.high, stock)}
                  </td>
                  <td>
                    {price(result.actual, stock)} <small>{percentChange(result.actual / result.before - 1)}</small>
                  </td>
                  <td>{result.held ? '✓ Yes' : '✕ No'}</td>
                  <td>{result.right === null ? '– No call' : result.right ? '✓ Right' : '✕ Wrong'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Scroll>
      )}
    </section>
  )
}
