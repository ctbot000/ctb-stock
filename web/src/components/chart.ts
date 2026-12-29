import { ColorType, type ChartOptions, CrosshairMode, type DeepPartial, type Time } from 'lightweight-charts'
import { useSyncExternalStore } from 'react'

const TOKENS = ['ink', 'ink-2', 'line', 'quiet', 'up', 'down', 'forecast'] as const
export type Token = (typeof TOKENS)[number]
export type Colours = Record<Token, string>

const dark = window.matchMedia('(prefers-color-scheme: dark)')

/** Charts are drawn on a canvas, which does not follow the style sheet by itself. */
export function useColourScheme(): string {
  return useSyncExternalStore(
    (changed) => {
      dark.addEventListener('change', changed)
      return () => dark.removeEventListener('change', changed)
    },
    () => (dark.matches ? 'dark' : 'light'),
  )
}

/** The colours of the style sheet, as they are now. */
export function coloursOf(element: HTMLElement): Colours {
  const probe = element.appendChild(document.createElement('span'))
  const entries = TOKENS.map((token) => {
    probe.style.color = `var(--${token})`
    return [token, getComputedStyle(probe).color] as const
  })
  probe.remove()
  return Object.fromEntries(entries) as Colours
}

/** The same colour, let through by so much. */
export const faded = (colour: string, opacity: number) =>
  colour.replace(/^rgb\((.+)\)$/, (_, parts: string) => `rgba(${parts}, ${opacity})`)

export function chartOptions(colours: Colours): DeepPartial<ChartOptions> {
  return {
    autoSize: true,
    layout: {
      // The logo is the credit that the licence of the chart library asks for.
      attributionLogo: true,
      background: { type: ColorType.Solid, color: 'transparent' },
      textColor: colours['ink-2'],
      fontFamily: getComputedStyle(document.body).fontFamily,
      fontSize: 12,
      panes: { separatorColor: colours.line, enableResize: false },
    },
    grid: { vertLines: { visible: false }, horzLines: { color: colours.line } },
    crosshair: {
      mode: CrosshairMode.Normal,
      vertLine: { color: colours['ink-2'], width: 1, labelVisible: false },
      horzLine: { visible: false, labelVisible: false },
    },
    rightPriceScale: { borderVisible: false, entireTextOnly: true },
    timeScale: { borderColor: colours.line, minBarSpacing: 0.05 },
    localization: { locale: 'en-US' },
    // The wheel and a finger moving up or down are for the page.
    handleScroll: { mouseWheel: false, vertTouchDrag: false },
    handleScale: { mouseWheel: false, axisPressedMouseMove: false },
  }
}

/** Days go in as text such as 2026-12-30, and come back as that or as its parts. */
export function dayOf(time: Time | undefined): string | null {
  if (time === undefined) return null
  if (typeof time === 'string') return time
  if (typeof time === 'number') return new Date(time * 1000).toISOString().slice(0, 10)
  return [time.year, time.month, time.day].map((part) => String(part).padStart(2, '0')).join('-')
}
