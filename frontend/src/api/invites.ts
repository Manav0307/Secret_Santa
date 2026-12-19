import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from './client'
import { queryKeys } from './queryClient'
import type { InvitePreview, MembershipResult } from './types'

/** `GET /invites/{code}`: 404 for unknown codes, 410 INVITE_EXPIRED once registration closed. */
export function useInvite(code: string) {
  return useQuery({
    queryKey: queryKeys.invite(code),
    queryFn: ({ signal }) => api<InvitePreview>(`/invites/${encodeURIComponent(code)}`, { signal }),
    staleTime: 0,
  })
}

function useMembershipChange() {
  const queryClient = useQueryClient()
  return () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.myExchanges })
    void queryClient.invalidateQueries({ queryKey: queryKeys.me, exact: true })
  }
}

/** `POST /invites/{code}/join`: reserves a spot (status `joined`), or rejoins after a withdrawal. */
export function useJoin(code: string) {
  const changed = useMembershipChange()
  return useMutation({
    mutationFn: () => api<MembershipResult>(`/invites/${encodeURIComponent(code)}/join`, { method: 'POST' }),
    onSuccess: changed,
  })
}

/** `POST /exchanges/{id}/confirm`: joined -> active, so the draw includes me. */
export function useConfirm() {
  const changed = useMembershipChange()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (exchangeId: string) =>
      api<MembershipResult>(`/exchanges/${encodeURIComponent(exchangeId)}/confirm`, { method: 'POST' }),
    onSuccess: (result) => {
      changed()
      void queryClient.invalidateQueries({ queryKey: queryKeys.exchange(result.exchangeId) })
    },
  })
}
