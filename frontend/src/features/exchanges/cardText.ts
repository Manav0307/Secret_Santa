import type { MyExchange } from '../../api/types'
import { TERMINAL_STATUSES } from '../../api/types'
import { formatDate, formatDateTime, formatRelative } from '../../lib/format'

/** Why an exchange ended, completing "Ended: …" (backend terminalReason values). */
export const TERMINAL_REASONS: Record<string, string> = {
  NOT_ENOUGH_PARTICIPANTS: 'fewer than 3 confirmed',
  PROVEN_INFEASIBLE: 'the restrictions made a valid draw impossible',
  RESOLUTION_NOT_COMPLETED: 'the restriction conflict was not resolved in time',
  NO_VALID_DRAW: 'no valid draw before the planning deadline',
  CANCELLED_BY_ORGANIZER: 'cancelled by the organizer',
  COMPLETED_BY_ORGANIZER: 'marked complete by the organizer',
  AUTO_COMPLETED: 'exchange day has passed',
}

export function terminalReasonText(ex: Pick<MyExchange, 'status' | 'terminalReason'>): string {
  if (ex.terminalReason && TERMINAL_REASONS[ex.terminalReason]) return TERMINAL_REASONS[ex.terminalReason]
  return ex.status.toLowerCase()
}

export function isTerminal(ex: Pick<MyExchange, 'status'>): boolean {
  return TERMINAL_STATUSES.includes(ex.status)
}

/** Confirmed participants, and people holding a spot who still have to confirm. */
export function participantCounts(ex: Pick<MyExchange, 'counts'>) {
  const active = ex.counts.active
  const pending = Math.max(0, ex.counts.joined - ex.counts.active)
  return { active, pending }
}

export interface CardSubtitle {
  text: string
  tone: 'normal' | 'danger'
}

/** The line under the card title (sample 2), from the viewer's point of view. */
export function cardSubtitle(ex: MyExchange, timeZone: string): CardSubtitle {
  const organizer = ex.role === 'organizer'
  const taking = ex.participantId !== null
  const normal = (text: string): CardSubtitle => ({ text, tone: 'normal' })

  if (ex.status === 'DISMISSED') return { text: 'Dismissed — Do not purchase or dispatch gifts.', tone: 'danger' }
  if (ex.status === 'CANCELLED') return normal('Cancelled by the organizer.')
  if (ex.status === 'COMPLETED') return normal(`Exchange completed on ${formatDate(ex.deadlines.exchangeAt, timeZone)}.`)

  if (ex.participationStatus === 'withdrawn') return normal('You withdrew from this exchange.')
  if (ex.participationStatus === 'removed') return normal('The organizer removed you from this exchange.')

  switch (ex.status) {
    case 'REGISTRATION': {
      if (ex.participationStatus === 'joined') {
        return normal('Confirm your participation so you are included in the draw.')
      }
      if (organizer) {
        const { pending } = participantCounts(ex)
        if (pending > 0) {
          return normal(
            `Invite link open. ${pending} ${pending === 1 ? 'member still needs' : 'members still need'} to confirm participation.`,
          )
        }
        return normal('Invite link open. Share it with your group.')
      }
      return normal("You're in. Add your wishlist and restrictions before registration closes.")
    }
    case 'PLANNING':
      return normal(
        organizer
          ? 'Registration closed. Start the draw when you are ready.'
          : 'Registration closed. Waiting for the organizer to start the draw.',
      )
    case 'DRAW_READY':
      return normal(
        organizer
          ? 'Provisional draw ready. Review it and finalize before the deadline.'
          : 'Provisional draw ready — do not purchase until finalized.',
      )
    case 'RESOLUTION_PENDING':
      return normal(
        taking
          ? 'Action may be needed: a restriction conflict is being resolved.'
          : 'A restriction conflict is being resolved with participants.',
      )
    case 'FINALIZED':
      return normal(
        taking
          ? 'Assignments locked. Purchase and wrap your gift before exchange day.'
          : 'Assignments locked. Participants are buying their gifts.',
      )
    default:
      return normal(ex.phaseLabel)
  }
}

export interface DeadlineLine {
  icon: string
  text: string
  tone: 'normal' | 'warning'
}

/** The dated line at the bottom of a card (sample 2). */
export function deadlineLine(ex: MyExchange, timeZone: string, now: Date = new Date()): DeadlineLine {
  const d = ex.deadlines
  switch (ex.status) {
    case 'REGISTRATION':
      return { icon: 'schedule', text: `Registration closes ${formatDateTime(d.registration, timeZone)}`, tone: 'normal' }
    case 'PLANNING':
      if (d.drawAutoStartAt && new Date(d.drawAutoStartAt) > now) {
        return { icon: 'autorenew', text: `Auto-draw starts ${formatRelative(d.drawAutoStartAt, now)}`, tone: 'normal' }
      }
      return { icon: 'schedule', text: `Planning ends ${formatDateTime(d.planning, timeZone)}`, tone: 'normal' }
    case 'DRAW_READY':
      return { icon: 'schedule', text: `Finalize by ${formatDateTime(d.planning, timeZone)}`, tone: 'normal' }
    case 'RESOLUTION_PENDING':
      return { icon: 'hourglass_top', text: `Must resolve by ${formatDateTime(d.planning, timeZone)}`, tone: 'warning' }
    case 'FINALIZED':
      return { icon: 'redeem', text: `Exchange on ${formatDateTime(d.exchangeAt, timeZone)}`, tone: 'normal' }
    default:
      return { icon: 'info', text: `Ended: ${terminalReasonText(ex)}`, tone: 'normal' }
  }
}
