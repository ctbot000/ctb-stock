import {
  type CustomData,
  type CustomSeriesOptions,
  customSeriesDefaultOptions,
  type ICustomSeriesPaneRenderer,
  type ICustomSeriesPaneView,
  type PaneRendererCustomData,
  type Time,
  type WhitespaceData,
} from 'lightweight-charts'

/** Where the price may be on a day, at the 2.5, 10, 25, 50, 75, 90 and 97.5 percent quantiles. */
export interface FanPoint extends CustomData<Time> {
  prices: number[]
}

// Between which quantiles, and how strongly each is shaded on top of the wider ones.
const BANDS = [
  [0, 6, 0.13],
  [1, 5, 0.17],
  [2, 4, 0.24],
] as const
const MIDDLE = 3

/** A forecast as shaded ranges that widen with time. */
export class Fan implements ICustomSeriesPaneView<Time, FanPoint, CustomSeriesOptions> {
  private data: PaneRendererCustomData<Time, FanPoint> | null = null
  private colour = ''

  renderer(): ICustomSeriesPaneRenderer {
    return {
      draw: (target, toY) =>
        target.useMediaCoordinateSpace(({ context }) => {
          const points = (this.data?.bars ?? []).map(({ x, originalData }) => ({
            x,
            ys: originalData.prices.map((price) => toY(price) ?? NaN),
          }))
          if (points.length < 2) return
          context.save()
          context.fillStyle = context.strokeStyle = this.colour
          for (const [low, high, opacity] of BANDS) {
            context.globalAlpha = opacity
            context.beginPath()
            for (const { x, ys } of points) context.lineTo(x, ys[low]!)
            for (const { x, ys } of points.toReversed()) context.lineTo(x, ys[high]!)
            context.fill()
          }
          context.globalAlpha = 1
          context.lineWidth = 2
          context.lineJoin = context.lineCap = 'round'
          context.beginPath()
          for (const { x, ys } of points) context.lineTo(x, ys[MIDDLE]!)
          context.stroke()
          context.restore()
        }),
    }
  }

  update(data: PaneRendererCustomData<Time, FanPoint>, options: CustomSeriesOptions): void {
    this.data = data
    this.colour = options.color
  }

  priceValueBuilder({ prices }: FanPoint): number[] {
    return [prices[0]!, prices.at(-1)!, prices[MIDDLE]!]
  }

  isWhitespace(data: FanPoint | WhitespaceData<Time>): data is WhitespaceData<Time> {
    return !('prices' in data)
  }

  defaultOptions(): CustomSeriesOptions {
    return { ...customSeriesDefaultOptions, priceLineVisible: false, lastValueVisible: false }
  }
}
