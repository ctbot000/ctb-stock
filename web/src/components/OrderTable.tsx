import { Link } from 'react-router'
import { api, type Order, reason, useRefresh } from '../api'
import { change, count, moment, money } from '../format'
import { Scroll } from './bits'

const KINDS = { market: 'market', limit: 'limit', stop: 'stop' }
const STATUS = { open: 'Waiting', filled: 'Filled', cancelled: 'Cancelled', rejected: 'Not filled' }

/** Orders, the latest first. `named` is for lists of more than one stock. */
export function OrderTable({ orders, caption, named = false }: { orders: Order[]; caption: string; named?: boolean }) {
  const refresh = useRefresh()
  const cancel = api.useMutation('delete', '/api/orders/{order_id}', {
    onSettled: () => refresh('/api/orders', '/api/holdings/{symbol}', '/api/account'),
  })
  const waiting = orders.some((order) => order.status === 'open')
  return (
    <>
      <Scroll>
        <table>
          <caption className="hidden">{caption}</caption>
          <thead>
            <tr>
              {named && <th scope="col">Stock</th>}
              <th scope="col">Order</th>
              <th scope="col">Price</th>
              <th scope="col">Amount</th>
              <th scope="col">Profit</th>
              <th scope="col">Status</th>
              {waiting && (
                <th scope="col">
                  <span className="hidden">Cancel</span>
                </th>
              )}
            </tr>
          </thead>
          <tbody>
            {orders.map((order) => (
              <tr key={order.id}>
                {named && (
                  <th scope="row">
                    <Link to={`/stocks/${encodeURIComponent(order.symbol)}`}>{order.name}</Link>
                  </th>
                )}
                <td>
                  {order.side === 'buy' ? 'Buy' : 'Sell'} {count(order.quantity)} <small>{KINDS[order.kind]}</small>
                </td>
                <td>{priceOf(order)}</td>
                <td>{order.amount === null ? '–' : change(order.amount, order.currency)}</td>
                <td>{order.profit === null ? '–' : change(order.profit, order.currency)}</td>
                <td>
                  <span title={order.note ?? undefined}>{STATUS[order.status]}</span>{' '}
                  <small>{moment(order.closed_at ?? order.placed_at)}</small>
                  {order.note && <small className="why">{order.note}</small>}
                </td>
                {waiting && (
                  <td>
                    {order.status === 'open' && (
                      <button
                        type="button"
                        className="button"
                        disabled={cancel.isPending}
                        onClick={() => cancel.mutate({ params: { path: { order_id: order.id } } })}
                      >
                        Cancel<span className="hidden"> the order for {order.name}</span>
                      </button>
                    )}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </Scroll>
      {cancel.isError && (
        <p className="wrong" role="status">
          {reason(cancel.error)}
        </p>
      )}
    </>
  )
}

function priceOf(order: Order): string {
  if (order.fill_price !== null) return money(order.fill_price, order.currency)
  return order.price === null ? '–' : money(order.price, order.currency)
}
