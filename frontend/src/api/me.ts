import { useQuery } from '@tanstack/react-query'
import { api } from './client'
import { queryKeys } from './queryClient'
import type { Me } from './types'

export function getMe(): Promise<Me> {
  return api<Me>('/me')
}

/** The signed-in user's profile (`GET /me`). */
export function useMe(enabled = true) {
  return useQuery({ queryKey: queryKeys.me, queryFn: getMe, enabled, staleTime: 60_000 })
}
