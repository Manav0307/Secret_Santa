import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from './client'
import { queryKeys } from './queryClient'
import type { DeleteMeResponse, Me, PatchMeBody } from './types'

export function getMe(): Promise<Me> {
  return api<Me>('/me')
}

/** The signed-in user's profile (`GET /me`). */
export function useMe(enabled = true) {
  return useQuery({ queryKey: queryKeys.me, queryFn: getMe, enabled, staleTime: 60_000 })
}

/** `PATCH /me`: display name (copied to every live exchange), timezone, email notifications. */
export function useUpdateMe() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: PatchMeBody) => api<Me>('/me', { method: 'PATCH', body }),
    onSuccess: (me) => {
      queryClient.setQueryData(queryKeys.me, me)
      // Names shown inside exchanges change too.
      void queryClient.invalidateQueries({ queryKey: ['exchange'] })
    },
  })
}

/** `DELETE /me`: 202 when deletion is scheduled; 409 ACCOUNT_IN_USE explains what blocks it. */
export function useDeleteAccount() {
  return useMutation({
    mutationFn: () => api<DeleteMeResponse>('/me', { method: 'DELETE' }),
  })
}
