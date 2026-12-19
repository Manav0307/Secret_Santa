import { QueryClient } from '@tanstack/react-query'
import { ApiError } from './errors'

/** Polling intervals (design §3.1 "Live updates"). Polling pauses while the tab is hidden. */
export const POLL_MS = {
  notifications: 60_000,
  exchange: 30_000,
  /** While a draw is queued or being recalculated. */
  fast: 5_000,
} as const

export function shouldRetry(failureCount: number, error: unknown): boolean {
  if (error instanceof ApiError && error.status >= 400 && error.status < 500) return false
  return failureCount < 2
}

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: shouldRetry,
        staleTime: 15_000,
        refetchOnWindowFocus: true,
        refetchIntervalInBackground: false,
      },
      mutations: { retry: false },
    },
  })
}

export const queryKeys = {
  me: ['me'] as const,
  myExchanges: ['me', 'exchanges'] as const,
  notifications: ['me', 'notifications'] as const,
  exchange: (id: string) => ['exchange', id] as const,
  invite: (code: string) => ['invite', code] as const,
}
