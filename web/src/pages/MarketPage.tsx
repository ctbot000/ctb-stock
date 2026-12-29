import { Link, useNavigate } from 'react-router'
import { api, type Market, pace, reason, type Stock, useMarkets, useSession } from '../api'
import { Change, Loading, MarketHours, Sparkline } from '../components/bits'
import { day, percent, price } from '../format'

export function MarketPage() {
  const { data: markets, error } = useMarkets()
  const { data: session } = useSession()
  const open = markets?.some((market) => market.open)
  const signedIn = Boolean(session?.user)
  const featured = api.useQuery('get', '/api/stocks', {}, { enabled: session && !signedIn, refetchInterval: pace(open) })
  const watched = api.useQuery('get', '/api/watchlist', {}, { enabled: signedIn, refetchInterval: pace(open) })
  const { data: stocks, error: missing } = signedIn ? watched : featured
  return (
    <>
      <title>CTB Stock</title>
      <h1 className="hidden">The market</h1>
      {markets ? <Markets markets={markets} /> : error ? <p className="wrong">{reason(error)}</p> : <Loading what="the markets" />}
      <section aria-labelledby="stocks">
        <h2 id="stocks">{signedIn ? 'Your watchlist' : 'Stocks'}</h2>
        {!signedIn && session && (
          <p>
            Where each may close next, going by how much it has been moving and what happened overnight on the other side
            of the world. <Link to="/sign-in">Open an account</Link> to trade with virtual money.
          </p>
        )}
        {stocks ? (
          <StockTable stocks={stocks} />
        ) : missing ? (
          <p className="wrong">{reason(missing)}</p>
        ) : (
          <Loading what="prices" />
        )}
      </section>
    </>
  )
}

function Markets({ markets }: { markets: Market[] }) {
  return (
    <div className="markets">
      {markets.map((market) => (
        <section key={market.key} aria-label={market.name}>
          <header>
            <h2>{market.name}</h2>
            <MarketHours market={market} />
          </header>
          <ul>
            {market.indexes.map((index) => (
              <li key={index.symbol}>
                <Link to={`/stocks/${index.symbol}`}>
                  <span className="name">{index.name}</span>
                  <strong>{index.quote ? price(index.quote.price, index) : '–'}</strong>
                  {index.quote && <Change ratio={index.quote.change_ratio} />}
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  )
}

function StockTable({ stocks }: { stocks: Stock[] }) {
  const navigate = useNavigate()
  if (!stocks.length) return <p>There is nothing here yet. Find a stock above, and choose Watch on its page.</p>
  return (
    <table className="stocks">
      <thead>
        <tr>
          <th scope="col">Stock</th>
          <th scope="col">Price</th>
          <th scope="col">Today</th>
          <th scope="col" className="wide">
            Past month
          </th>
          <th scope="col" className="medium">
            Next close, 8 times in 10
          </th>
          <th scope="col" className="medium">
            Chance of a rise
          </th>
        </tr>
      </thead>
      <tbody>
        {stocks.map((stock) => {
          const address = `/stocks/${encodeURIComponent(stock.symbol)}`
          return (
            // The link does for keyboards and screen readers what the whole row does for a pointer.
            <tr
              key={stock.symbol}
              onClick={(event) => {
                if (!(event.target as Element).closest('a')) navigate(address)
              }}
            >
              <th scope="row">
                <Link to={address}>{stock.name}</Link>
                <small>
                  {stock.symbol} · {stock.exchange}
                </small>
                {stock.forecast && (
                  <small className="narrow">
                    Next close {price(stock.forecast.low, stock)} to {price(stock.forecast.high, stock)}
                  </small>
                )}
              </th>
              <td>{stock.quote ? price(stock.quote.price, stock) : '–'}</td>
              <td>{stock.quote && <Change ratio={stock.quote.change_ratio} />}</td>
              <td className="wide">
                <Sparkline closes={stock.closes} />
              </td>
              <td className="medium">
                {stock.forecast ? (
                  <>
                    {price(stock.forecast.low, stock)} to {price(stock.forecast.high, stock)}
                    <small>{day(stock.forecast.day)}</small>
                  </>
                ) : (
                  '–'
                )}
              </td>
              <td className="medium">{stock.forecast ? percent(stock.forecast.up, 0) : '–'}</td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}
