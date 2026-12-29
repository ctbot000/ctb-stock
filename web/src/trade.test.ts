import { describe, expect, it } from 'vitest'
import { affordable, estimate } from './trade'

const KRX = { commission: 0.00015, sell_tax: 0.002 }
const US = { commission: 0.001, sell_tax: 0 }

describe('estimate', () => {
  it('adds fees to what is paid, and takes them from what is got', () => {
    const bought = estimate('buy', 10, 10_000, KRX)
    expect(bought.fees).toBeCloseTo(15)
    expect(bought.total).toBeCloseTo(100_015)
    const sold = estimate('sell', 10, 10_000, KRX)
    expect(sold.fees).toBeCloseTo(215)
    expect(sold.total).toBeCloseTo(99_785)
  })
})

describe('affordable', () => {
  // As the service works it out: the value and the fees, each rounded to the smallest coin.
  const cost = (shares: number, price: number, commission: number, smallest: number) => {
    const inCoins = (amount: number) => Math.round(amount / smallest)
    return inCoins(shares * price) + inCoins(shares * price * commission)
  }

  it.each([
    [KRX, 1, 10_000_000, [997, 5_010, 10_000, 108_900, 1_155_000]],
    [US, 0.01, 10_000, [0.37, 1.01, 25.5, 187.33, 999, 9_990.01]],
  ])('is the most shares there is money for', (market, smallest, money, prices) => {
    for (const price of prices) {
      const shares = affordable(money, price, market, smallest)
      const has = Math.round(money / smallest)
      expect(cost(shares, price, market.commission, smallest)).toBeLessThanOrEqual(has)
      expect(cost(shares + 1, price, market.commission, smallest)).toBeGreaterThan(has)
    }
  })

  it('is none without money or a price', () => {
    expect(affordable(0, 10, US, 0.01)).toBe(0)
    expect(affordable(5, 10, US, 0.01)).toBe(0)
    expect(affordable(100, 0, US, 0.01)).toBe(0)
    expect(affordable(100, Number.NaN, US, 0.01)).toBe(0)
  })
})
