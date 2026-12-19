import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from './client'
import { isApiError } from './errors'
import { POLL_MS, queryKeys } from './queryClient'
import type {
  Assignment,
  AuditEntry,
  DrawState,
  ExchangeView,
  GiftPlan,
  Incident,
  IncidentType,
  MembershipResult,
  Paged,
  Participant,
  PatchExchangeBody,
  Proposal,
  Restriction,
  RestrictionDirection,
  ResolutionSummary,
  WishItem,
  Wishlist,
} from './types'

/*
 * Hooks for the exchange workspace (design §3.2–§3.8). Every sub-resource lives under
 * ['exchange', id, ...], so invalidating the exchange refreshes whatever tab is open.
 * Assignment data stays in the query cache (memory) only: never localStorage, never logged.
 */

const path = (id: string, rest = '') => `/exchanges/${encodeURIComponent(id)}${rest}`

export const workspaceKeys = {
  participants: (id: string) => [...queryKeys.exchange(id), 'participants'] as const,
  audit: (id: string) => [...queryKeys.exchange(id), 'audit'] as const,
  wishlist: (id: string) => [...queryKeys.exchange(id), 'wishlist'] as const,
  assignment: (id: string) => [...queryKeys.exchange(id), 'assignment'] as const,
  giftPlan: (id: string) => [...queryKeys.exchange(id), 'gift-plan'] as const,
  restrictions: (id: string) => [...queryKeys.exchange(id), 'restrictions'] as const,
  proposals: (id: string) => [...queryKeys.exchange(id), 'proposals'] as const,
  resolution: (id: string) => [...queryKeys.exchange(id), 'resolution'] as const,
  incidents: (id: string) => [...queryKeys.exchange(id), 'incidents'] as const,
}

/** Fast polling while a draw is queued or being recalculated; otherwise every 30 s. */
export function exchangePollMs(view: ExchangeView | undefined): number | false {
  if (!view) return false
  const queued = view.status === 'PLANNING' && Boolean(view.draw?.requested)
  if (queued || view.draw?.recalculating) return POLL_MS.fast
  return POLL_MS.exchange
}

/** `GET /exchanges/{id}`, polled; drives the whole workspace. */
export function useWorkspaceExchange(id: string) {
  return useQuery({
    queryKey: queryKeys.exchange(id),
    queryFn: ({ signal }) => api<ExchangeView>(path(id), { signal }),
    refetchInterval: (query) => exchangePollMs(query.state.data),
  })
}

/** Refreshes the exchange (and every open tab) plus the dashboard after an action. */
function useExchangeChanged(id: string) {
  const queryClient = useQueryClient()
  return () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.exchange(id) })
    void queryClient.invalidateQueries({ queryKey: queryKeys.myExchanges })
  }
}

// ---------------------------------------------------------------- organizer (§3.2, §3.6)
export function usePatchExchange(id: string) {
  const queryClient = useQueryClient()
  const changed = useExchangeChanged(id)
  return useMutation({
    mutationFn: ({ body, version }: { body: PatchExchangeBody; version: number }) =>
      api<ExchangeView>(path(id), { method: 'PATCH', body, ifMatch: version }),
    onSuccess: (view) => {
      queryClient.setQueryData(queryKeys.exchange(id), view)
      changed()
    },
    onError: (error) => {
      // Someone else saved first: load their version so the user can retry on top of it.
      if (isApiError(error, 'VERSION_CONFLICT') || isApiError(error, 'DEADLINE_PASSED')) changed()
    },
  })
}

export function useCancelExchange(id: string) {
  const changed = useExchangeChanged(id)
  return useMutation({
    mutationFn: (reason: string | null) =>
      api<{ id: string; status: string }>(path(id, '/cancel'), {
        method: 'POST',
        body: reason ? { reason } : {},
      }),
    onSuccess: changed,
  })
}

export function useStartDraw(id: string) {
  const changed = useExchangeChanged(id)
  return useMutation({
    mutationFn: () => api<{ status: 'queued' }>(path(id, '/draw'), { method: 'POST' }),
    onSuccess: changed,
  })
}

export function useFinalize(id: string) {
  const changed = useExchangeChanged(id)
  return useMutation({
    mutationFn: () => api<DrawState & { warning?: string }>(path(id, '/finalize'), { method: 'POST' }),
    onSuccess: changed,
    // A 409 (withdrawal since the draw, or a concurrent change): reload the real state.
    onError: changed,
  })
}

export function useComplete(id: string) {
  const changed = useExchangeChanged(id)
  return useMutation({
    mutationFn: () => api<{ exchangeId: string; status: string }>(path(id, '/complete'), { method: 'POST' }),
    onSuccess: changed,
  })
}

export function useRotateInvite(id: string) {
  const changed = useExchangeChanged(id)
  return useMutation({
    mutationFn: () => api<{ inviteCode: string; inviteUrl: string }>(path(id, '/invite/rotate'), { method: 'POST' }),
    onSuccess: changed,
  })
}

export function useParticipants(id: string) {
  return useQuery({
    queryKey: workspaceKeys.participants(id),
    queryFn: ({ signal }) =>
      api<{ participants: Participant[] }>(path(id, '/participants'), { signal }).then((r) => r.participants),
  })
}

export function useRemoveParticipant(id: string) {
  const changed = useExchangeChanged(id)
  return useMutation({
    mutationFn: (participantId: string) =>
      api<unknown>(path(id, `/participants/${encodeURIComponent(participantId)}`), { method: 'DELETE' }),
    onSuccess: changed,
  })
}

export const AUDIT_PAGE = 20

export function useAudit(id: string, enabled: boolean) {
  return useInfiniteQuery({
    queryKey: workspaceKeys.audit(id),
    queryFn: ({ pageParam, signal }) => {
      const qs = new URLSearchParams({ limit: String(AUDIT_PAGE) })
      if (pageParam) qs.set('cursor', pageParam)
      return api<Paged<AuditEntry>>(path(id, `/audit?${qs}`), { signal })
    },
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.nextCursor ?? undefined,
    enabled,
  })
}

// ---------------------------------------------------------------- membership (§3.3)
export function useWithdraw(id: string) {
  const changed = useExchangeChanged(id)
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (reason: string | null) =>
      api<MembershipResult & { message?: string }>(path(id, '/withdraw'), {
        method: 'POST',
        body: reason ? { reason } : {},
      }),
    onSuccess: () => {
      changed()
      void queryClient.invalidateQueries({ queryKey: queryKeys.me, exact: true })
    },
  })
}

// ---------------------------------------------------------------- wishlist, assignment (§3.4)
export function useWishlist(id: string, enabled = true) {
  return useQuery({
    queryKey: workspaceKeys.wishlist(id),
    queryFn: ({ signal }) => api<Wishlist>(path(id, '/wishlist'), { signal }),
    enabled,
  })
}

export function useSaveWishlist(id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: { note: string | null; items: WishItem[] }) =>
      api<Wishlist>(path(id, '/wishlist'), { method: 'PUT', body }),
    onSuccess: (saved) => queryClient.setQueryData(workspaceKeys.wishlist(id), saved),
  })
}

export function useMyAssignment(id: string, enabled = true) {
  return useQuery({
    queryKey: workspaceKeys.assignment(id),
    queryFn: ({ signal }) => api<Assignment>(path(id, '/my-assignment'), { signal }),
    enabled,
    // Recalculating takes seconds: check again quickly so the new match shows up.
    refetchInterval: (query) => (query.state.data?.status === 'recalculating' ? POLL_MS.fast : POLL_MS.exchange),
  })
}

export type GiftPlanResponse = GiftPlan | { status: string }

export function isGiftPlan(value: GiftPlanResponse | undefined): value is GiftPlan {
  return Boolean(value) && !('status' in (value as object))
}

export function useGiftPlan(id: string, enabled: boolean) {
  return useQuery({
    queryKey: workspaceKeys.giftPlan(id),
    queryFn: ({ signal }) => api<GiftPlanResponse>(path(id, '/gift-plan'), { signal }),
    enabled,
  })
}

export function useSaveGiftPlan(id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: Partial<Pick<GiftPlan, 'idea' | 'store' | 'link' | 'estimatedPrice'>>) =>
      api<GiftPlan>(path(id, '/gift-plan'), { method: 'PUT', body }),
    onSuccess: (saved) => queryClient.setQueryData(workspaceKeys.giftPlan(id), saved),
  })
}

// ---------------------------------------------------------------- restrictions (§3.5)
export function useRestrictions(id: string, enabled = true) {
  return useQuery({
    queryKey: workspaceKeys.restrictions(id),
    queryFn: ({ signal }) => api<{ restrictions: Restriction[]; limit: number }>(path(id, '/restrictions'), { signal }),
    enabled,
  })
}

export function useAddRestriction(id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: { otherParticipantId: string; direction: RestrictionDirection }) =>
      api<Restriction & { warnings: string[] }>(path(id, '/restrictions'), { method: 'POST', body }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: workspaceKeys.restrictions(id) }),
  })
}

export function useDeleteRestriction(id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (restrictionId: string) =>
      api<unknown>(path(id, `/restrictions/${encodeURIComponent(restrictionId)}`), { method: 'DELETE' }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: workspaceKeys.restrictions(id) }),
  })
}

// ---------------------------------------------------------------- resolution (§3.7)
export function useMyProposals(id: string, enabled: boolean) {
  return useQuery({
    queryKey: workspaceKeys.proposals(id),
    queryFn: ({ signal }) =>
      api<{ proposals: Proposal[] }>(path(id, '/resolution/my-proposals'), { signal }).then((r) => r.proposals),
    enabled,
    refetchInterval: POLL_MS.exchange,
  })
}

export function useResolutionSummary(id: string, enabled: boolean) {
  return useQuery({
    queryKey: workspaceKeys.resolution(id),
    queryFn: ({ signal }) => api<ResolutionSummary>(path(id, '/resolution'), { signal }),
    enabled,
    refetchInterval: POLL_MS.exchange,
  })
}

export function useRespondToProposal(id: string) {
  const changed = useExchangeChanged(id)
  return useMutation({
    mutationFn: ({ proposalId, decision }: { proposalId: string; decision: 'ACCEPT' | 'DECLINE' }) =>
      api<{ proposalId: string; status: string }>(
        path(id, `/resolution/proposals/${encodeURIComponent(proposalId)}/respond`),
        { method: 'POST', body: { decision } },
      ),
    onSuccess: changed,
    onError: changed,
  })
}

// ---------------------------------------------------------------- incidents (§3.8)
export function useIncidents(id: string, enabled: boolean) {
  return useQuery({
    queryKey: workspaceKeys.incidents(id),
    queryFn: ({ signal }) =>
      api<{ incidents: Incident[] }>(path(id, '/incidents'), { signal }).then((r) => r.incidents),
    enabled,
  })
}

export function useReportIncident(id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: { type: IncidentType; description: string }) =>
      api<Incident>(path(id, '/incidents'), { method: 'POST', body }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: workspaceKeys.incidents(id) })
      void queryClient.invalidateQueries({ queryKey: workspaceKeys.audit(id) })
    },
  })
}

export function useUpdateIncident(id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({
      incidentId,
      status,
      organizerNote,
    }: {
      incidentId: string
      status: 'acknowledged' | 'resolved'
      organizerNote?: string
    }) =>
      api<Incident>(path(id, `/incidents/${encodeURIComponent(incidentId)}`), {
        method: 'PATCH',
        body: organizerNote ? { status, organizerNote } : { status },
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: workspaceKeys.incidents(id) })
      void queryClient.invalidateQueries({ queryKey: workspaceKeys.audit(id) })
    },
  })
}
