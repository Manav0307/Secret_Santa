import type { RestrictionDirection, ResolutionSummary } from '../../api/types'

/**
 * The round number inside a proposal id. The id is the backend's base64url token of
 * "cycle#round#giver#recipient" (santa/resolution.py); it only ever names the caller's own restriction.
 */
export function proposalRound(proposalId: string): number | null {
  try {
    const b64 = proposalId.replace(/-/g, '+').replace(/_/g, '/')
    const raw = atob(b64 + '='.repeat((4 - (b64.length % 4)) % 4))
    const round = Number(raw.split('#')[1])
    return Number.isInteger(round) && round > 0 ? round : null
  } catch {
    return null
  }
}

/** "Allow receiving a gift from" / "Allow giving a gift to": the change a proposal asks for. */
export function proposedChange(direction: RestrictionDirection | null): string {
  return direction === 'NOT_GIVE_TO' ? 'Allow giving a gift to' : 'Allow receiving a gift from'
}

/** "0 accepted · 0 declined · 1 pending" (plus expired when any). */
export function approvalsLine(a: ResolutionSummary['approvals']): string {
  const parts = [`${a.accepted} accepted`, `${a.declined} declined`, `${a.pending} pending`]
  if (a.expired) parts.push(`${a.expired} expired`)
  return parts.join(' · ')
}
