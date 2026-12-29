import type { Market } from './api'

export type Side = 'buy' | 'sell'

/** What a trade comes to, before it is made. The service works out the exact amounts. */
export function estimate(side: Side, quantity: number, price: number, market: Pick<Market, 'commission' | 'sell_tax'>) {
  const value = quantity * price
  const fees = value * (market.commission + (side === 'sell' ? market.sell_tax : 0))
  return { value, fees, total: side === 'buy' ? value + fees : value - fees }
}

/** The most shares that money buys, fees included. */
export function affordable(money: number, price: number, market: Pick<Market, 'commission'>, smallest: number): number {
  if (!(price > 0)) return 0
  // Value and fees are each rounded to the smallest coin, which can make room for one more, or one less.
  let shares = Math.floor(money / (price * (1 + market.commission))) + 1
  while (shares > 0 && rounded(shares * price, smallest) + rounded(shares * price * market.commission, smallest) > money + smallest / 1e3) shares -= 1
  return shares
}

const rounded = (amount: number, smallest: number) => Math.round(amount / smallest) * smallest
