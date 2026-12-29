import { type FormEvent, useState } from 'react'
import { Link, useLocation } from 'react-router'
import { api, type Market, type Order, pace, reason, type Stock, useRefresh, useSession } from '../api'
import { count, decimals, moment, money, percent } from '../format'
import { affordable, estimate, type Side } from '../trade'
import { Choice } from './bits'

const SIDES = [
  ['buy', 'Buy'],
  ['sell', 'Sell'],
] as const
const KINDS = [
  ['market', 'Market'],
  ['limit', 'Limit'],
  ['stop', 'Stop'],
] as const
type Kind = (typeof KINDS)[number][0]
const PARTS = [
  [0.25, '25%'],
  [0.5, '50%'],
  [1, 'Max'],
] as const

export function OrderTicket({ stock, market }: { stock: Stock; market: Market }) {
  const { data: session } = useSession()
  const { pathname } = useLocation()
  if (!session) return null
  if (!session.user)
    return (
      <section className="ticket" aria-labelledby="trade">
        <h2 id="trade">Trade</h2>
        <p>Buy and sell {stock.name} at real prices with virtual money.</p>
        <Link className="button strong" to="/sign-in" state={{ from: pathname }}>
          Sign in to trade
        </Link>
      </section>
    )
  return <Ticket stock={stock} market={market} />
}

function Ticket({ stock, market }: { stock: Stock; market: Market }) {
  const { currency, symbol } = stock
  const refresh = useRefresh()
  const [side, setSide] = useState<Side>('buy')
  const [kind, setKind] = useState<Kind>('market')
  const [quantity, setQuantity] = useState('')
  const [wanted, setWanted] = useState('')
  const { data: holding } = api.useQuery(
    'get',
    '/api/holdings/{symbol}',
    { params: { path: { symbol } } },
    { refetchInterval: pace(market.open) },
  )
  const place = api.useMutation('post', '/api/orders', {
    onSuccess: () => setQuantity(''),
    onSettled: () => refresh('/api/holdings/{symbol}', '/api/orders', '/api/account', '/api/account/history'),
  })

  const now = stock.quote?.price ?? 0
  const price = kind === 'market' ? now : Number(wanted)
  const shares = Number(quantity)
  const smallest = 10 ** -decimals(currency)
  const most = !holding ? 0 : side === 'buy' ? affordable(holding.spendable, price, market, smallest) : holding.sellable
  const { fees, total } = estimate(side, shares, price, market)

  function submit(event: FormEvent) {
    event.preventDefault()
    place.mutate({ body: { symbol, side, kind, quantity: shares, price: kind === 'market' ? null : wanted } })
  }

  return (
    <section className="ticket" aria-labelledby="trade">
      <h2 id="trade">Trade</h2>
      <form onSubmit={submit}>
        <Choice
          label="Buy or sell"
          name="side"
          options={SIDES}
          value={side}
          onChange={(chosen) => {
            setSide(chosen)
            place.reset()
          }}
          className="sides"
        />
        <Choice
          label="Kind of order"
          name="kind"
          options={KINDS}
          value={kind}
          onChange={(chosen) => {
            setKind(chosen)
            place.reset()
            if (chosen !== 'market' && !wanted) setWanted(String(now))
          }}
        />
        {kind !== 'market' && (
          <label className="field">
            {kind === 'limit' ? 'Limit price' : 'Stop price'}
            <input
              inputMode="decimal"
              autoComplete="off"
              required
              value={wanted}
              onChange={(event) => setWanted(event.target.value.replace(/[^\d.]/g, ''))}
            />
          </label>
        )}
        <label className="field">
          Shares
          <input
            inputMode="numeric"
            autoComplete="off"
            required
            placeholder="0"
            value={quantity}
            onChange={(event) => setQuantity(event.target.value.replace(/\D/g, '').slice(0, 7))}
          />
        </label>
        <div className="parts">
          {PARTS.map(([part, text]) => (
            <button key={text} type="button" className="button" disabled={!most} onClick={() => setQuantity(String(Math.floor(most * part)))}>
              {text}
            </button>
          ))}
        </div>
        <dl>
          <div>
            <dt>{side === 'buy' ? 'To spend' : 'To sell'}</dt>
            <dd>{holding && (side === 'buy' ? money(holding.spendable, currency) : `${count(holding.sellable)} shares`)}</dd>
          </div>
          <div>
            <dt>
              Fees <small>{rates(side, market)}</small>
            </dt>
            <dd>{money(fees, currency)}</dd>
          </div>
          <div className="total">
            <dt>{side === 'buy' ? 'You pay about' : 'You get about'}</dt>
            <dd>{money(total, currency)}</dd>
          </div>
        </dl>
        <button type="submit" className={`button strong ${side}`} disabled={!shares || !price || place.isPending}>
          {side === 'buy' ? 'Buy' : 'Sell'} {shares ? count(shares) : ''} {shares === 1 ? 'share' : 'shares'}
        </button>
        <p className="note">{explain(kind, side, price ? money(price, currency) : 'your price', market)}</p>
        <div role="status">
          {place.isError && <p className="wrong">{reason(place.error)}</p>}
          {place.isSuccess && <p className="done">{outcome(place.data, market)}</p>}
        </div>
      </form>
      {holding && holding.quantity > 0 && holding.average_cost !== null && stock.quote && (
        <p className="held">
          You hold {count(holding.quantity)} at {money(holding.average_cost, currency)} each, worth{' '}
          {money(holding.quantity * stock.quote.price, currency)} now.
        </p>
      )}
    </section>
  )
}

function rates(side: Side, market: Market): string {
  const commission = `${percent(market.commission, 3).replace(/0+%$/, '%')}`
  return side === 'sell' && market.sell_tax ? `${commission} and ${percent(market.sell_tax, 2)} tax` : commission
}

function explain(kind: Kind, side: Side, price: string, market: Market): string {
  const opens = !market.open && market.changes_at ? ` The market opens ${moment(market.changes_at)}.` : ''
  if (kind === 'market')
    return market.open ? 'Fills at once, at the price at that moment.' : `Fills at the first price once the market is open.${opens}`
  if (kind === 'limit') return `Waits until the price is ${price} or ${side === 'buy' ? 'lower' : 'higher'}.${opens}`
  return `Waits until the price ${side === 'buy' ? 'rises' : 'falls'} to ${price}, then fills at the price at that moment.${opens}`
}

function outcome(order: Order, market: Market): string {
  const shares = `${count(order.quantity)} ${order.quantity === 1 ? 'share' : 'shares'}`
  if (order.status === 'filled')
    return `${order.side === 'buy' ? 'Bought' : 'Sold'} ${shares} at ${money(order.fill_price!, order.currency)}, for ${money(Math.abs(order.amount!), order.currency)} with fees.`
  if (order.status === 'open') return `Order placed for ${shares}. ${market.open ? 'It waits for its price.' : 'It waits for the market to open.'}`
  return `The order was not filled. ${order.note ?? ''}`
}
