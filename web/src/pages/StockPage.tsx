import { useParams } from 'react-router'
import { api, pace, reason, type Stock, useMarket, useRefresh, useSession } from '../api'
import { Change, Loading, MarketHours } from '../components/bits'
import { ForecastPanel } from '../components/ForecastPanel'
import { OrderTable } from '../components/OrderTable'
import { OrderTicket } from '../components/OrderTicket'
import { PriceChart } from '../components/PriceChart'
import { change, price } from '../format'

export function StockPage() {
  const symbol = useParams().symbol!.toUpperCase()
  // Another stock is another page: nothing typed or chosen for one carries over to the next.
  return <Page key={symbol} symbol={symbol} />
}

function Page({ symbol }: { symbol: string }) {
  const where = { params: { path: { symbol } } }
  const { data: stock, error } = api.useQuery('get', '/api/stocks/{symbol}', where, {
    refetchInterval: ({ state }) => (state.error ? false : pace(state.data?.quote?.trading)),
  })
  const market = useMarket(stock?.market)
  // What is known of finished days changes once a day.
  const seldom = { enabled: Boolean(stock), staleTime: 300_000, refetchInterval: 600_000 }
  const { data: bars, error: noBars } = api.useQuery('get', '/api/stocks/{symbol}/bars', where, seldom)
  const { data: forecast, error: noForecast } = api.useQuery('get', '/api/stocks/{symbol}/forecast', where, seldom)

  if (error && !stock)
    return (
      <section className="message">
        <title>{`${symbol} · CTB Stock`}</title>
        <h1>{symbol}</h1>
        <p>{reason(error)}</p>
      </section>
    )
  if (!stock || !market) return <Loading what={symbol} />
  return (
    <>
      <title>{`${stock.name} · CTB Stock`}</title>
      <header className="stock">
        <div>
          <h1>{stock.name}</h1>
          <p>
            {stock.symbol} · {stock.exchange} · <MarketHours market={market} />
          </p>
        </div>
        {stock.quote && (
          <p className="price">
            <strong>{price(stock.quote.price, stock)}</strong>
            <Change
              ratio={stock.quote.change_ratio}
              amount={
                stock.kind === 'index'
                  ? stock.quote.change.toLocaleString('en-US', { signDisplay: 'exceptZero', maximumFractionDigits: 2 }).replace('-', '−')
                  : change(stock.quote.change, stock.currency)
              }
            />
          </p>
        )}
        {stock.kind === 'stock' && <Watch stock={stock} />}
      </header>
      <div className={stock.kind === 'stock' ? 'with-ticket' : undefined}>
        <div className="main">
          {bars?.length ? (
            <PriceChart stock={stock} market={market} finished={bars} forecast={forecast} />
          ) : noBars ? (
            <p className="wrong">{reason(noBars)}</p>
          ) : bars ? (
            <p>There are no past prices of it.</p>
          ) : (
            <Loading what="past prices" />
          )}
        </div>
        {stock.kind === 'stock' && (
          <aside>
            <OrderTicket stock={stock} market={market} />
          </aside>
        )}
        <div className="main">
          {forecast ? (
            <ForecastPanel stock={stock} forecast={forecast} />
          ) : noForecast ? (
            <section aria-labelledby="closing">
              <h2 id="closing">Where it may close</h2>
              <p>There is no forecast. {reason(noForecast)}</p>
            </section>
          ) : (
            <Loading what="the forecast" />
          )}
          <Orders symbol={stock.symbol} />
        </div>
      </div>
    </>
  )
}

function Watch({ stock: { symbol } }: { stock: Stock }) {
  const signedIn = Boolean(useSession().data?.user)
  const refresh = useRefresh()
  const { data: holding } = api.useQuery('get', '/api/holdings/{symbol}', { params: { path: { symbol } } }, { enabled: signedIn })
  const after = { onSettled: () => refresh('/api/holdings/{symbol}', '/api/watchlist') }
  const watch = api.useMutation('put', '/api/watchlist/{symbol}', after)
  const unwatch = api.useMutation('delete', '/api/watchlist/{symbol}', after)
  if (!signedIn || !holding) return null
  return (
    <button
      type="button"
      className="button watch"
      aria-pressed={holding.watched}
      disabled={watch.isPending || unwatch.isPending}
      onClick={() => (holding.watched ? unwatch : watch).mutate({ params: { path: { symbol } } })}
    >
      <span aria-hidden="true">{holding.watched ? '★' : '☆'}</span> {holding.watched ? 'Watching' : 'Watch'}
    </button>
  )
}

function Orders({ symbol }: { symbol: string }) {
  const signedIn = Boolean(useSession().data?.user)
  const { data } = api.useQuery('get', '/api/orders', {}, {
    enabled: signedIn,
    refetchInterval: ({ state }) => (state.data?.some((order) => order.status === 'open') ? 5_000 : false),
  })
  const orders = signedIn ? data?.filter((order) => order.symbol === symbol) : undefined
  if (!orders?.length) return null
  return (
    <section aria-labelledby="orders">
      <h2 id="orders">Your orders</h2>
      <OrderTable orders={orders} caption="Your orders for this stock, latest first" />
    </section>
  )
}
