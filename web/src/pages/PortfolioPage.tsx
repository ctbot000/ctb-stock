import { useMemo, useRef } from 'react'
import { Link, Navigate } from 'react-router'
import { api, type Books, pace, reason, useMarkets, useRefresh, useSession } from '../api'
import { Change, Loading, Scroll } from '../components/bits'
import { LineChart } from '../components/LineChart'
import { OrderTable } from '../components/OrderTable'
import { change, count, dayIn, money } from '../format'

export function PortfolioPage() {
  const { data: session } = useSession()
  if (!session) return <Loading what="your portfolio" />
  if (!session.user) return <Navigate to="/sign-in" replace state={{ from: '/portfolio' }} />
  return <Portfolio />
}

function Portfolio() {
  const open = useMarkets().data?.some((market) => market.open)
  const { data: account, error } = api.useQuery('get', '/api/account', {}, { refetchInterval: pace(open) })
  const { data: history } = api.useQuery('get', '/api/account/history', {}, { staleTime: 60_000 })
  const { data: orders } = api.useQuery('get', '/api/orders', {}, {
    refetchInterval: ({ state }) => (state.data?.some((order) => order.status === 'open') ? 5_000 : false),
  })
  if (!account) return error ? <p className="wrong">{reason(error)}</p> : <Loading what="your portfolio" />
  const waiting = orders?.filter((order) => order.status === 'open') ?? []
  const past = orders?.filter((order) => order.status !== 'open') ?? []
  return (
    <>
      <title>Portfolio · CTB Stock</title>
      <h1>Portfolio</h1>
      <div className="books">
        {account.books.map((books) => (
          <Account key={books.currency} books={books} history={history?.[books.currency] ?? []} />
        ))}
      </div>
      {waiting.length > 0 && (
        <section aria-labelledby="waiting">
          <h2 id="waiting">Waiting orders</h2>
          <OrderTable orders={waiting} caption="Orders waiting to be filled, latest first" named />
        </section>
      )}
      <section aria-labelledby="past">
        <h2 id="past">Past orders</h2>
        {past.length ? (
          <OrderTable orders={past} caption="Orders filled or ended, latest first" named />
        ) : (
          <p>
            There are none yet. <Link to="/">Pick a stock</Link> to buy the first.
          </p>
        )}
      </section>
      <StartOver books={account.books} />
    </>
  )
}

/** The account in one currency: they are kept apart, and never exchanged. */
function Account({ books, history }: { books: Books; history: { day: string; worth: number }[] }) {
  const { currency } = books
  const zone = useMarkets().data?.find((market) => market.currency === currency)?.timezone
  const [days, lines] = useMemo(() => {
    const points = new Map(history.map(({ day, worth }) => [day, worth]))
    // And as it stands now, which is worked out again with every price.
    if (zone) points.set(dayIn(zone, new Date().toISOString()), books.worth)
    const sorted = [...points].toSorted(([a], [b]) => a.localeCompare(b))
    return [sorted.map(([day]) => day), [{ name: 'Worth', values: sorted.map(([, worth]) => worth), colour: 'ink' as const }]]
  }, [history, books.worth, zone])
  const show = useMemo(() => (value: number) => money(value, currency), [currency])
  return (
    <section aria-label={books.market}>
      <h2>{books.market}</h2>
      <p className="worth">
        <strong>{show(books.worth)}</strong>
        <Change ratio={books.gain_ratio} amount={change(books.gain, currency)} />
      </p>
      <dl>
        <div>
          <dt>Latest trading day</dt>
          <dd>{change(books.change_today, currency)}</dd>
        </div>
        <div>
          <dt>Cash</dt>
          <dd>{show(books.cash)}</dd>
        </div>
        <div>
          <dt>Free to spend</dt>
          <dd>{show(books.spendable)}</dd>
        </div>
        <div>
          <dt>Started with</dt>
          <dd>{show(books.started)}</dd>
        </div>
      </dl>
      {days.length > 1 ? (
        <LineChart days={days} lines={lines} show={show} table="Worth as a table" />
      ) : (
        <p className="note">Its worth over time will be drawn here from the second day on.</p>
      )}
      {books.positions.length > 0 ? (
        <Scroll>
          <table className="positions">
            <caption className="hidden">Shares held in {books.market}</caption>
            <thead>
              <tr>
                <th scope="col">Stock</th>
                <th scope="col" className="medium">
                  Price
                </th>
                <th scope="col">Worth</th>
                <th scope="col">Gain</th>
              </tr>
            </thead>
            <tbody>
              {books.positions.map((position) => (
                <tr key={position.symbol}>
                  <th scope="row">
                    <Link to={`/stocks/${encodeURIComponent(position.symbol)}`}>{position.name}</Link>
                    <small>
                      {count(position.quantity)} {position.quantity === 1 ? 'share' : 'shares'} at {show(position.average_cost)}
                    </small>
                  </th>
                  <td className="medium">
                    {show(position.price)}
                    <small>
                      <Change ratio={position.change_ratio} />
                    </small>
                  </td>
                  <td>{show(position.value)}</td>
                  <td>
                    {change(position.gain, currency)}
                    <small>
                      <Change ratio={position.gain_ratio} />
                    </small>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Scroll>
      ) : (
        <p>No shares are held here.</p>
      )}
    </section>
  )
}

function StartOver({ books }: { books: Books[] }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const refresh = useRefresh()
  const restart = api.useMutation('post', '/api/account/restart', {
    onSuccess: async () => {
      dialog.current?.close()
      await refresh('/api/account', '/api/account/history', '/api/orders', '/api/holdings/{symbol}')
    },
  })
  return (
    <section aria-labelledby="restart">
      <h2 id="restart">Start over</h2>
      <p>Clear every position and order, and begin again with new virtual money.</p>
      <button type="button" className="button" onClick={() => dialog.current?.showModal()}>
        Start over…
      </button>
      <dialog ref={dialog} aria-labelledby="sure">
        <h2 id="sure">Start over?</h2>
        <p>
          Your positions, orders and history will be deleted for good. You will have{' '}
          {books.map((each) => money(each.started, each.currency)).join(' and ')} again.
        </p>
        {restart.isError && <p className="wrong">{reason(restart.error)}</p>}
        <div className="actions">
          <button type="button" className="button" onClick={() => dialog.current?.close()}>
            Keep it
          </button>
          <button type="button" className="button strong" disabled={restart.isPending} onClick={() => restart.mutate({})}>
            Delete and start over
          </button>
        </div>
      </dialog>
    </section>
  )
}
