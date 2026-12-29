import { describe, expect, it } from 'vitest'
import { reason } from './api'
import { change, day, dayIn, fullDay, moment, money, percent, percentChange, price } from './format'

describe('money', () => {
  it('has the decimals of its currency', () => {
    expect(money(1234567, 'KRW')).toBe('₩1,234,567')
    expect(money(1234.5, 'USD')).toBe('$1,234.50')
  })

  it('shows the direction of a change by its sign', () => {
    expect(change(500, 'KRW')).toBe('+₩500')
    expect(change(-0.25, 'USD')).toBe('−$0.25')
    expect(change(0, 'USD')).toBe('$0.00')
  })

  it('leaves the currency out for an index', () => {
    expect(price(5225.594, { kind: 'index', currency: 'KRW' })).toBe('5,225.59')
    expect(price(5225.594, { kind: 'stock', currency: 'USD' })).toBe('$5,225.59')
  })
})

it('shows percentages', () => {
  expect(percent(0.569)).toBe('56.9%')
  expect(percent(0.569, 0)).toBe('57%')
  expect(percentChange(-0.0123)).toBe('−1.23%')
  expect(percentChange(0.0123)).toBe('+1.23%')
  expect(percentChange(0.000001)).toBe('0.00%')
})

describe('dates', () => {
  it('shows a trading day as it is, wherever the reader is', () => {
    expect(day('2026-12-30')).toBe('Wed, Dec 30')
    expect(fullDay('2026-12-30')).toBe('Wed, Dec 30, 2026')
  })

  it('knows what day it is on an exchange', () => {
    expect(dayIn('Asia/Seoul', '2026-12-29T20:00:00Z')).toBe('2026-12-30')
    expect(dayIn('America/New_York', '2026-12-29T20:00:00Z')).toBe('2026-12-29')
  })

  it('says no more about a moment than is needed', () => {
    const now = new Date(2026, 11, 29, 15, 0)
    const at = (...time: [number, number, number, number]) => moment(new Date(2026, ...time).toISOString(), now)
    expect(at(11, 29, 9, 5)).toBe('09:05')
    expect(at(11, 31, 0, 0)).toBe('Thu 00:00')
    expect(at(11, 28, 9, 5)).toBe('Dec 28 09:05')
  })
})

describe('reason', () => {
  it('is what the service says is wrong', () => {
    expect(reason({ detail: 'That name is taken.' })).toBe('That name is taken.')
    expect(reason({ detail: [{ msg: 'Input should be a number' }, { msg: 'Field required' }] })).toBe(
      'Input should be a number. Field required.',
    )
    expect(reason(new TypeError('Failed to fetch'))).toBe('The service did not answer. Try again in a moment.')
  })
})
