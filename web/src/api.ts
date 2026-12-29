import { QueryClient, useQueryClient } from '@tanstack/react-query'
import createFetchClient from 'openapi-fetch'
import createClient from 'openapi-react-query'
import type { components, paths } from './schema'

type Schemas = components['schemas']
export type Stock = Schemas['StockOut']
export type Quote = Schemas['QuoteOut']
export type Market = Schemas['MarketOut']
export type Bar = Schemas['BarOut']
export type Forecast = Schemas['ForecastOut']
export type Horizon = Schemas['HorizonOut']
export type Verdict = Schemas['PriceRecord']['verdict']
export type Order = Schemas['OrderOut']
export type Books = Schemas['BooksOut']
export type Match = Schemas['Match']

export const api = createClient(createFetchClient<paths>({ baseUrl: '' }))

/** The service explains what is wrong with a request in `detail`, or a list of things that are. */
export function reason(error: unknown): string {
  const detail = (error as { detail?: string | { msg: string }[] } | null)?.detail
  if (typeof detail === 'string') return detail
  return detail?.map(({ msg }) => `${msg}.`).join(' ') ?? 'The service did not answer. Try again in a moment.'
}

const explained = (error: unknown) => (error as { detail?: unknown } | null)?.detail !== undefined

export const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: (count, error) => !explained(error) && count < 2, staleTime: 2_000 } },
})

export type Path = keyof paths

/** Fetches what has changed again, wherever it is on the page. */
export function useRefresh() {
  const client = useQueryClient()
  return (...changed: Path[]) =>
    Promise.all(changed.map((path) => client.invalidateQueries({ queryKey: ['get', path] })))
}

export const useSession = () => api.useQuery('get', '/api/session', {}, { staleTime: Infinity })

export const useMarkets = () => api.useQuery('get', '/api/markets', {}, { refetchInterval: 10_000 })

export function useMarket(key: string | undefined): Market | undefined {
  return useMarkets().data?.find((market) => market.key === key)
}

/** How often to ask for prices: seldom while nothing is traded. */
export const pace = (open: boolean | undefined) => (open === false ? 60_000 : 5_000)
