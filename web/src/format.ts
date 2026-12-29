const LOCALE = 'en-US'

const formats = new Map<string, Intl.NumberFormat>()

function format(value: number, options: Intl.NumberFormatOptions): string {
  const key = JSON.stringify(options)
  const made = formats.get(key) ?? new Intl.NumberFormat(LOCALE, options)
  formats.set(key, made)
  return made.format(value).replace('-', '−')
}

const signed = { signDisplay: 'exceptZero' } as const

export const money = (amount: number, currency: string) => format(amount, { style: 'currency', currency })

export const change = (amount: number, currency: string) => format(amount, { style: 'currency', currency, ...signed })

export const count = (value: number) => format(value, { maximumFractionDigits: 0 })

export const compact = (value: number) => format(value, { notation: 'compact', maximumFractionDigits: 1 })

export const percent = (ratio: number, digits = 1) =>
  format(ratio, { style: 'percent', minimumFractionDigits: digits, maximumFractionDigits: digits })

export const percentChange = (ratio: number, digits = 2) =>
  format(ratio, { style: 'percent', minimumFractionDigits: digits, maximumFractionDigits: digits, ...signed })

/** A price of a stock in its currency, or the level of an index, which has none. */
export const price = (value: number, stock: { kind: string; currency: string }) =>
  stock.kind === 'index' ? format(value, { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : money(value, stock.currency)

export const decimals = (currency: string) => (currency === 'KRW' ? 0 : 2)

/** A trading day, such as 2026-12-30: the same everywhere, whatever the time zone. */
export function day(text: string, options: Intl.DateTimeFormatOptions = {}): string {
  const shown = { weekday: 'short', month: 'short', day: 'numeric', ...options } as const
  return new Date(`${text}T00:00:00Z`).toLocaleDateString(LOCALE, { ...shown, timeZone: 'UTC' })
}

export const fullDay = (text: string) => day(text, { year: 'numeric' })

const clockTime = { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' } as const

/** A moment on the reader's clock, with the day if it is not today. */
export function moment(text: string, now = new Date()): string {
  const then = new Date(text)
  const time = then.toLocaleTimeString(LOCALE, clockTime)
  if (then.toDateString() === now.toDateString()) return time
  const soon = Math.abs(then.getTime() - now.getTime()) < 6 * 86_400_000 && then > now
  const options = soon ? ({ weekday: 'short' } as const) : ({ month: 'short', day: 'numeric' } as const)
  return `${then.toLocaleDateString(LOCALE, options)} ${time}`
}

/** The day it is at a moment in a time zone, as 2026-12-30. */
export const dayIn = (timezone: string, text: string) =>
  new Intl.DateTimeFormat('en-CA', { timeZone: timezone, dateStyle: 'short' }).format(new Date(text))
