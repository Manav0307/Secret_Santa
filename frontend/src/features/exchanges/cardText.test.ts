import { describe, expect, it } from 'vitest'
import { EXCHANGE_STATUSES, type ExchangeStatus } from '../../api/types'
import { makeExchange } from '../../test/fixtures'
import { cardSubtitle, deadlineLine, participantCounts, terminalReasonText } from './cardText'

const TZ = 'Asia/Kolkata'
const NOW = new Date('2026-12-19T12:00:00Z')
const deadlines = {
  registration: '2026-12-20T18:29:00Z',
  planning: '2026-12-22T18:29:00Z',
  drawAutoStartAt: '2026-12-21T16:00:00Z',
  exchangeAt: '2026-12-25T12:00:00Z',
}

const participant = (status: ExchangeStatus, extra = {}) =>
  makeExchange({ status, role: 'participant', participantId: 'p1', participationStatus: 'active', deadlines, ...extra })
const organizerOnly = (status: ExchangeStatus, extra = {}) =>
  makeExchange({ status, role: 'organizer', participantId: null, participationStatus: null, deadlines, ...extra })

describe('card subtitle', () => {
  const expected: Record<ExchangeStatus, string> = {
    REGISTRATION: "You're in. Add your wishlist and restrictions before registration closes.",
    PLANNING: 'Registration closed. Waiting for the organizer to start the draw.',
    DRAW_READY: 'Provisional draw ready — do not purchase until finalized.',
    RESOLUTION_PENDING: 'Action may be needed: a restriction conflict is being resolved.',
    FINALIZED: 'Assignments locked. Purchase and wrap your gift before exchange day.',
    COMPLETED: 'Exchange completed on 25 Dec 2026.',
    CANCELLED: 'Cancelled by the organizer.',
    DISMISSED: 'Dismissed — Do not purchase or dispatch gifts.',
  }

  it.each(EXCHANGE_STATUSES.map((s) => [s]))('participant view of %s', (status) => {
    const sub = cardSubtitle(participant(status), TZ)
    expect(sub.text).toBe(expected[status])
    expect(sub.tone).toBe(status === 'DISMISSED' ? 'danger' : 'normal')
  })

  it('speaks to an organizer who does not take part', () => {
    expect(cardSubtitle(organizerOnly('PLANNING'), TZ).text).toBe('Registration closed. Start the draw when you are ready.')
    expect(cardSubtitle(organizerOnly('DRAW_READY'), TZ).text).toMatch(/finalize before the deadline/)
    expect(cardSubtitle(organizerOnly('FINALIZED'), TZ).text).toBe('Assignments locked. Participants are buying their gifts.')
    expect(cardSubtitle(organizerOnly('RESOLUTION_PENDING'), TZ).text).toMatch(/being resolved with participants/)
  })

  it('counts members still to confirm during registration', () => {
    expect(cardSubtitle(organizerOnly('REGISTRATION', { counts: { joined: 9, active: 7 } }), TZ).text).toBe(
      'Invite link open. 2 members still need to confirm participation.',
    )
    expect(cardSubtitle(organizerOnly('REGISTRATION', { counts: { joined: 4, active: 3 } }), TZ).text).toMatch(
      /1 member still needs/,
    )
    expect(cardSubtitle(organizerOnly('REGISTRATION', { counts: { joined: 3, active: 3 } }), TZ).text).toBe(
      'Invite link open. Share it with your group.',
    )
  })

  it('reminds a joined participant to confirm, and explains withdrawals and removals', () => {
    expect(cardSubtitle(participant('REGISTRATION', { participationStatus: 'joined' }), TZ).text).toMatch(/Confirm/)
    expect(cardSubtitle(participant('PLANNING', { participationStatus: 'withdrawn' }), TZ).text).toBe(
      'You withdrew from this exchange.',
    )
    expect(cardSubtitle(participant('REGISTRATION', { participationStatus: 'removed' }), TZ).text).toMatch(/removed/)
  })
})

describe('deadline line', () => {
  it.each([
    ['REGISTRATION', 'schedule', 'Registration closes 20 Dec, 11:59 PM IST', 'normal'],
    ['PLANNING', 'autorenew', 'Auto-draw starts in 2d 4h', 'normal'],
    ['DRAW_READY', 'schedule', 'Finalize by 22 Dec, 11:59 PM IST', 'normal'],
    ['RESOLUTION_PENDING', 'hourglass_top', 'Must resolve by 22 Dec, 11:59 PM IST', 'warning'],
    ['FINALIZED', 'redeem', 'Exchange on 25 Dec, 5:30 PM IST', 'normal'],
    ['COMPLETED', 'info', 'Ended: exchange day has passed', 'normal'],
    ['CANCELLED', 'info', 'Ended: cancelled by the organizer', 'normal'],
    ['DISMISSED', 'info', 'Ended: fewer than 3 confirmed', 'normal'],
  ] as const)('%s', (status, icon, text, tone) => {
    const reasons: Partial<Record<ExchangeStatus, string>> = {
      COMPLETED: 'AUTO_COMPLETED',
      CANCELLED: 'CANCELLED_BY_ORGANIZER',
      DISMISSED: 'NOT_ENOUGH_PARTICIPANTS',
    }
    const ex = participant(status, { terminalReason: reasons[status] ?? null })
    expect(deadlineLine(ex, TZ, NOW)).toEqual({ icon, text, tone })
  })

  it('shows the planning end once the auto-draw time has passed', () => {
    const later = new Date('2026-12-21T17:00:00Z')
    expect(deadlineLine(participant('PLANNING'), TZ, later).text).toBe('Planning ends 22 Dec, 11:59 PM IST')
  })

  it('names every terminal reason and falls back to the status', () => {
    expect(terminalReasonText({ status: 'DISMISSED', terminalReason: 'PROVEN_INFEASIBLE' })).toMatch(/impossible/)
    expect(terminalReasonText({ status: 'DISMISSED', terminalReason: 'NO_VALID_DRAW' })).toMatch(/no valid draw/)
    expect(terminalReasonText({ status: 'DISMISSED', terminalReason: 'RESOLUTION_NOT_COMPLETED' })).toMatch(/not resolved/)
    expect(terminalReasonText({ status: 'COMPLETED', terminalReason: 'COMPLETED_BY_ORGANIZER' })).toMatch(/organizer/)
    expect(terminalReasonText({ status: 'CANCELLED', terminalReason: null })).toBe('cancelled')
  })

  it('splits counts into active and still-to-confirm', () => {
    expect(participantCounts({ counts: { joined: 9, active: 7 } })).toEqual({ active: 7, pending: 2 })
    expect(participantCounts({ counts: { joined: 2, active: 3 } })).toEqual({ active: 3, pending: 0 })
  })
})
