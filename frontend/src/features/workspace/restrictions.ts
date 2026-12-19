import type { Participant, Restriction, RestrictionDirection } from '../../api/types'

export const DIRECTIONS: { value: RestrictionDirection; title: string; help: string }[] = [
  {
    value: 'NOT_RECEIVE_FROM',
    title: 'From whom would you prefer not to receive a gift?',
    help: 'Blocks them from being your Secret Santa.',
  },
  {
    value: 'NOT_GIVE_TO',
    title: 'To whom would you prefer not to give?',
    help: 'Blocks you from buying a gift for them.',
  },
]

/** "Prefer not to receive a gift from" / "Prefer not to give a gift to". */
export function directionSentence(direction: RestrictionDirection | null): string {
  return direction === 'NOT_GIVE_TO' ? 'Prefer not to give a gift to' : 'Prefer not to receive a gift from'
}

/**
 * People I can restrict in `direction`: not me, only people holding a spot (joined or active), and
 * nobody I already restrict in that same direction.
 */
export function pickerOptions(
  participants: Participant[],
  restrictions: Restriction[],
  direction: RestrictionDirection,
): Participant[] {
  const taken = new Set(restrictions.filter((r) => r.direction === direction).map((r) => r.otherParticipantId))
  return participants
    .filter((p) => !p.isMe && (p.status === 'joined' || p.status === 'active') && !taken.has(p.participantId))
    .sort((a, b) => a.displayName.localeCompare(b.displayName))
}

export function slotsLeft(restrictions: Restriction[], limit: number): number {
  return Math.max(0, limit - restrictions.length)
}
