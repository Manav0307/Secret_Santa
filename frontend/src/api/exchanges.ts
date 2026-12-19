import { useInfiniteQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { api } from './client'
import { queryKeys } from './queryClient'
import type { CreateExchangeBody, CreateExchangeResponse, MyExchange, Paged } from './types'

export const MY_EXCHANGES_PAGE = 50

/** `GET /me/exchanges`, newest first, 50 per page, "Load more" through `nextCursor`. */
export function useMyExchanges() {
  return useInfiniteQuery({
    queryKey: queryKeys.myExchanges,
    queryFn: ({ pageParam, signal }) => {
      const qs = new URLSearchParams({ limit: String(MY_EXCHANGES_PAGE) })
      if (pageParam) qs.set('cursor', pageParam)
      return api<Paged<MyExchange>>(`/me/exchanges?${qs}`, { signal })
    },
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.nextCursor ?? undefined,
  })
}

// `GET /exchanges/{id}` lives in ./workspace (useWorkspaceExchange), with the workspace's polling.

/** `POST /exchanges`. The server stays the authority on every rule. */
export function useCreateExchange() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: CreateExchangeBody) =>
      api<CreateExchangeResponse>('/exchanges', { method: 'POST', body }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.myExchanges })
      void queryClient.invalidateQueries({ queryKey: queryKeys.me, exact: true })
    },
  })
}
