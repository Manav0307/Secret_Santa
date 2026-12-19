import { afterEach, describe, expect, it } from 'vitest'
import { EXCHANGE_STATUSES, type ExchangeStatus, type Participant, type Restriction } from '../../api/types'
import { exchangePollMs } from '../../api/workspace'
import { safeExternalUrl } from '../../lib/links'
import { iso, makeView, type ViewOverrides } from '../../test/fixtures'
import { auditSummary } from './audit'
import { formatCountdown, isUrgent, tickInterval } from './countdown'
import { buildPatch, editableFields, initialEditForm } from './editExchange'
import { lifecycleSteps } from './lifecycle'
import { approvalsLine, proposalRound, proposedChange } from './resolution'
import { pickerOptions, slotsLeft } from './restrictions'
import { forgetReveal, isRevealed, rememberReveal, revealKey } from './reveal'
import { resolveTab, statusBanner, visibleTabs } from './tabs'
import { EMPTY_DRAFT, validateItem, wishlistBody, wishlistChanged } from './wishlist'

const TZ = 'Asia/Kolkata'
const ids = (status: ExchangeStatus, viewer: ViewOverrides['viewer'] = {}) =>
  visibleTabs(makeView({ status, viewer })).map((t) => t.id)

describe('visibleTabs', () => {
  it('shows everything that applies to an organizer who participates', () => {
    expect(ids('REGISTRATION')).toEqual(['overview', 'participants', 'wishlist', 'restrictions', 'assignment', 'incidents'])
    expect(ids('RESOLUTION_PENDING')).toContain('resolution')
    expect(ids('FINALIZED')).toEqual([
      'overview',
      'participants',
      'wishlist',
      'restrictions',
      'assignment',
      'incidents',
    ])
  })

  it('shows Resolution only while a conflict is being resolved', () => {
    for (const status of EXCHANGE_STATUSES) {
      expect(ids(status).includes('resolution')).toBe(status === 'RESOLUTION_PENDING')
    }
  })

  it('hides the participant tabs from an organizer who does not take part', () => {
    const tabs = ids('DRAW_READY', { participantId: null, participationStatus: null })
    expect(tabs).toEqual(['overview', 'participants', 'incidents'])
    expect(visibleTabs(makeView({ status: 'DRAW_READY', viewer: { participantId: null, participationStatus: null } })).at(-1)?.label).toBe(
      'Audit Trail',
    )
  })

  it('gives a participant Incidents from FINALIZED on, never the audit trail', () => {
    const participant = { isOrganizer: false }
    expect(ids('DRAW_READY', participant)).not.toContain('incidents')
    const finalized = visibleTabs(makeView({ status: 'FINALIZED', viewer: participant }))
    expect(finalized.find((t) => t.id === 'incidents')?.label).toBe('Incidents')
    expect(ids('COMPLETED', participant)).toContain('incidents')
    expect(visibleTabs(makeView({ status: 'FINALIZED' })).find((t) => t.id === 'incidents')?.label).toBe(
      'Incidents & Audit',
    )
  })

  it('shows Assignment to confirmed participants only, and not once the exchange was called off', () => {
    expect(ids('DRAW_READY', { isOrganizer: false, participationStatus: 'joined' })).not.toContain('assignment')
    expect(ids('DRAW_READY', { isOrganizer: false, participationStatus: 'joined' })).toContain('wishlist')
    expect(ids('CANCELLED', { isOrganizer: false })).not.toContain('assignment')
    expect(ids('DISMISSED', { isOrganizer: false })).not.toContain('assignment')
    expect(ids('COMPLETED', { isOrganizer: false })).toContain('assignment')
  })

  it('hides wishlist and restrictions after withdrawing', () => {
    expect(ids('REGISTRATION', { isOrganizer: false, participationStatus: 'withdrawn' })).toEqual([
      'overview',
      'participants',
    ])
  })

  it('falls back to Overview for an unknown or hidden ?tab=', () => {
    const view = makeView({ status: 'DRAW_READY', viewer: { isOrganizer: false } })
    expect(resolveTab(view, 'assignment')).toBe('assignment')
    expect(resolveTab(view, 'resolution')).toBe('overview')
    expect(resolveTab(view, 'nonsense')).toBe('overview')
    expect(resolveTab(view, null)).toBe('overview')
  })
})

describe('statusBanner', () => {
  it('has one banner for every status', () => {
    for (const status of EXCHANGE_STATUSES) {
      expect(statusBanner(makeView({ status }), TZ).text).not.toBe('')
    }
  })

  it('uses the sample texts and colours', () => {
    expect(statusBanner(makeView({ status: 'DRAW_READY', draw: { version: 3, requested: true, recalculating: false, locked: false } }), TZ)).toMatchObject({
      variant: 'warning',
      text: 'Assignment is provisional and may change if someone withdraws. Do not purchase yet.',
    })
    expect(statusBanner(makeView({ status: 'RESOLUTION_PENDING' }), TZ)).toMatchObject({ variant: 'warning', pulse: true })
    expect(statusBanner(makeView({ status: 'FINALIZED' }), TZ).variant).toBe('success')
    expect(statusBanner(makeView({ status: 'FINALIZED' }), TZ).text).toMatch(/^Draw finalized — Assignments are locked/)
    expect(statusBanner(makeView({ status: 'DISMISSED' }), TZ)).toMatchObject({
      variant: 'error',
      text: 'Exchange dismissed — Do not purchase or dispatch gifts.',
    })
  })

  it('shows why a cancelled exchange ended', () => {
    const banner = statusBanner(makeView({ status: 'CANCELLED', terminalReason: 'CANCELLED_BY_ORGANIZER' }), TZ)
    expect(banner.text).toContain('cancelled by the organizer')
    expect(banner.variant).toBe('error')
  })

  it('reports a queued draw and a recalculation', () => {
    const queued = makeView({ status: 'PLANNING', draw: { version: null, requested: true, recalculating: false, locked: false } })
    expect(statusBanner(queued, TZ).text).toContain('The draw is running')
    const stale = makeView({ status: 'DRAW_READY', draw: { version: 2, requested: true, recalculating: true, locked: false } })
    expect(statusBanner(stale, TZ).text).toContain('being updated')
  })
})

describe('exchangePollMs', () => {
  it('polls fast only while a draw is queued or recalculating', () => {
    expect(exchangePollMs(makeView())).toBe(30_000)
    expect(
      exchangePollMs(makeView({ status: 'PLANNING', draw: { version: null, requested: true, recalculating: false, locked: false } })),
    ).toBe(5000)
    expect(
      exchangePollMs(makeView({ status: 'DRAW_READY', draw: { version: 1, requested: true, recalculating: true, locked: false } })),
    ).toBe(5000)
    expect(
      exchangePollMs(makeView({ status: 'DRAW_READY', draw: { version: 1, requested: true, recalculating: false, locked: false } })),
    ).toBe(30_000)
  })
})

describe('lifecycleSteps', () => {
  it('marks done, now and upcoming from the status, with the draw version', () => {
    const steps = lifecycleSteps(
      makeView({ status: 'DRAW_READY', draw: { version: 3, requested: true, recalculating: false, locked: false } }),
      TZ,
    )
    expect(steps.map((s) => s.state)).toEqual(['done', 'now', 'upcoming', 'upcoming'])
    expect(steps[1].title).toBe('Provisional draw v3')
  })

  it('stops the remaining steps of an exchange that was called off', () => {
    const now = new Date()
    const view = makeView({
      status: 'DISMISSED',
      deadlines: { registration: iso(-10, now), planning: iso(20, now), drawAutoStartAt: null, exchangeAt: iso(100, now) },
    })
    expect(lifecycleSteps(view, TZ, now).map((s) => s.state)).toEqual(['done', 'stopped', 'stopped', 'stopped'])
  })

  it('completes every step after the exchange', () => {
    const steps = lifecycleSteps(makeView({ status: 'COMPLETED' }), TZ)
    expect(steps.every((s) => s.state === 'done')).toBe(true)
  })
})

const people: Participant[] = [
  { participantId: 'me', displayName: 'Manav Motiramani', status: 'active', isOrganizer: true, isMe: true },
  { participantId: 'a', displayName: 'Ananya Nair', status: 'joined', isOrganizer: false, isMe: false },
  { participantId: 'r', displayName: 'Rahul Verma', status: 'active', isOrganizer: false, isMe: false },
  { participantId: 'k', displayName: 'Kabir Shah', status: 'withdrawn', isOrganizer: false, isMe: false },
  { participantId: 'x', displayName: 'Xavier Gone', status: 'removed', isOrganizer: false, isMe: false },
  { participantId: 'c', displayName: 'Chirag Mehta', status: 'active', isOrganizer: false, isMe: false },
]

const restriction = (other: string, direction: Restriction['direction']): Restriction => ({
  restrictionId: `r-${other}-${direction}`,
  direction,
  otherParticipantId: other,
  otherDisplayName: other,
  status: 'active',
  createdAt: iso(-1),
})

describe('restriction picker', () => {
  it('excludes me, people not holding a spot, and people already restricted in that direction', () => {
    const mine = [restriction('c', 'NOT_RECEIVE_FROM')]
    expect(pickerOptions(people, mine, 'NOT_RECEIVE_FROM').map((p) => p.participantId)).toEqual(['a', 'r'])
    // the other direction still allows Chirag
    expect(pickerOptions(people, mine, 'NOT_GIVE_TO').map((p) => p.participantId)).toEqual(['a', 'c', 'r'])
  })

  it('counts free slots', () => {
    expect(slotsLeft([], 3)).toBe(3)
    expect(slotsLeft([restriction('a', 'NOT_GIVE_TO'), restriction('r', 'NOT_GIVE_TO')], 3)).toBe(1)
    expect(slotsLeft([1, 2, 3, 4].map((n) => restriction(String(n), 'NOT_GIVE_TO')), 3)).toBe(0)
  })
})

describe('wishlist validation', () => {
  it('accepts a full item and builds the wire form', () => {
    const { item, errors } = validateItem({
      title: '  Brass Dabara Set ',
      url: 'https://example.org/dabara',
      price: '750',
      priority: '1',
      notes: 'Any colour',
    })
    expect(errors).toEqual({})
    expect(item).toEqual({
      title: 'Brass Dabara Set',
      url: 'https://example.org/dabara',
      estimatedPrice: 750,
      priority: 1,
      notes: 'Any colour',
    })
  })

  it('rejects a missing or long title, non-https links, negative prices and bad priorities', () => {
    const { errors } = validateItem({ ...EMPTY_DRAFT, title: '', url: 'http://shop.example', price: '-1', priority: '4' })
    expect(Object.keys(errors).sort()).toEqual(['price', 'priority', 'title', 'url'])
    expect(validateItem({ ...EMPTY_DRAFT, title: 'x'.repeat(121) }).errors.title).toMatch(/120/)
    expect(validateItem({ ...EMPTY_DRAFT, title: 'Ok', url: 'javascript:alert(1)' }).errors.url).toBeDefined()
    expect(validateItem({ ...EMPTY_DRAFT, title: 'Ok', price: '1.234' }).errors.price).toMatch(/decimal/)
    expect(validateItem({ ...EMPTY_DRAFT, title: 'Ok', price: '0' }).item?.estimatedPrice).toBe(0)
  })

  it('detects unsaved changes', () => {
    const saved = { note: 'Size M', items: [{ id: 'i1', title: 'Mug', priority: 2, url: null, notes: null }] }
    expect(wishlistChanged(saved, { note: 'Size M ', items: [{ id: 'i1', title: 'Mug', priority: 2 }] })).toBe(false)
    expect(wishlistChanged(saved, { note: 'Size L', items: saved.items })).toBe(true)
    expect(wishlistChanged(saved, { note: 'Size M', items: [] })).toBe(true)
    expect(wishlistBody({ note: '   ', items: [] })).toEqual({ note: null, items: [] })
  })
})

describe('reveal memory', () => {
  afterEach(() => sessionStorage.clear())

  it('is remembered per exchange and draw version, in sessionStorage only', () => {
    expect(isRevealed('ex-1', 3)).toBe(false)
    rememberReveal('ex-1', 3)
    expect(isRevealed('ex-1', 3)).toBe(true)
    expect(isRevealed('ex-1', 4)).toBe(false) // a new draw starts wrapped
    expect(isRevealed('ex-2', 3)).toBe(false)
    expect(sessionStorage.getItem(revealKey('ex-1', 3))).toBe('1')
    expect(localStorage.length).toBe(0)
    forgetReveal('ex-1', 3)
    expect(isRevealed('ex-1', 3)).toBe(false)
  })
})

describe('countdown formatting', () => {
  it('formats the time left', () => {
    expect(formatCountdown((14 * 60 + 22) * 60_000)).toBe('14h 22m left')
    expect(formatCountdown((2 * 24 + 4) * 3_600_000)).toBe('2d 4h left')
    expect(formatCountdown(4 * 60_000 + 12_000)).toBe('4m 12s left')
    expect(formatCountdown(42_000)).toBe('42s left')
    expect(formatCountdown(0)).toBe('Expired')
    expect(formatCountdown(-5000)).toBe('Expired')
  })

  it('ticks every second and turns urgent in the last hour', () => {
    expect(isUrgent(30 * 60_000)).toBe(true)
    expect(isUrgent(2 * 3_600_000)).toBe(false)
    expect(tickInterval(30 * 60_000)).toBe(1000)
    expect(tickInterval(5 * 3_600_000)).toBe(30_000)
  })
})

describe('edit exchange rules', () => {
  it('locks fields whose deadline has passed', () => {
    const planning = editableFields(makeView({ status: 'PLANNING' }))
    expect(planning.registrationDurationHours).toBe(false)
    expect(planning.maxParticipants).toBe(false)
    expect(planning.planningDurationHours).toBe(true)
    expect(planning.budgetMax).toBe(true)
    expect(planning.drawAutoStartHours).toBe(true)

    const started = editableFields(
      makeView({ status: 'PLANNING', draw: { version: null, requested: true, recalculating: false, locked: false } }),
    )
    expect(started.drawAutoStartHours).toBe(false)

    const finalized = editableFields(makeView({ status: 'FINALIZED' }))
    expect(finalized.budgetMin).toBe(false)
    expect(finalized.exchangeAt).toBe(true)
    expect(finalized.name).toBe(true)

    const done = editableFields(makeView({ status: 'COMPLETED' }))
    expect(Object.values(done).every((v) => !v)).toBe(true)
  })

  it('sends only editable fields that changed', () => {
    const view = makeView({ status: 'REGISTRATION' })
    const form = { ...initialEditForm(view, TZ), budgetMax: '1500', name: 'New name' }
    const { body, errors } = buildPatch(form, view, TZ, editableFields(view))
    expect(errors).toEqual({})
    expect(body).toEqual({ budgetMax: 1500, name: 'New name' })
  })

  it('reports nothing to save and invalid numbers', () => {
    const view = makeView()
    const same = buildPatch(initialEditForm(view, TZ), view, TZ, editableFields(view))
    expect(same.errors.form).toBe('Nothing has changed yet.')
    const bad = buildPatch({ ...initialEditForm(view, TZ), maxParticipants: '3.5' }, view, TZ, editableFields(view))
    expect(bad.errors.maxParticipants).toBeDefined()
  })

  it('sends the exchange date as UTC from the exchange timezone', () => {
    const view = makeView()
    const form = { ...initialEditForm(view, TZ), exchangeAt: '2027-01-02T17:30' }
    expect(buildPatch(form, view, TZ, editableFields(view)).body.exchangeAt).toBe('2027-01-02T12:00:00.000Z')
  })
})

describe('audit summaries', () => {
  const entry = (eventType: string, metadata: Record<string, unknown> = {}) => ({
    id: '1',
    eventType,
    actorName: 'Manav Motiramani',
    metadata,
    createdAt: iso(-1),
  })
  it('summarises events without sensitive detail', () => {
    expect(auditSummary(entry('EXCHANGE_CREATED'))).toBe('Exchange created by Manav Motiramani')
    expect(auditSummary(entry('STATUS_CHANGED', { from: 'REGISTRATION', to: 'PLANNING' }))).toBe('REGISTRATION → PLANNING')
    expect(auditSummary(entry('DRAW_CREATED', { version: 3, participantCount: 12, changedCount: null }))).toBe(
      'Draw v3 generated (12 active)',
    )
    expect(auditSummary(entry('PARTICIPANT_WITHDREW', { phase: 'planning' }))).toContain('redraw queued')
    expect(auditSummary({ ...entry('RESTRICTION_ADDED'), actorName: 'System' })).toBe('A restriction was added')
    expect(auditSummary(entry('SOMETHING_NEW'))).toBe('Something new')
  })
})

describe('resolution helpers', () => {
  it('reads the round from a proposal id', () => {
    const id = btoa('1#2#P1#P2').replace(/=+$/, '').replace(/\+/g, '-').replace(/\//g, '_')
    expect(proposalRound(id)).toBe(2)
    expect(proposalRound('not-a-token!')).toBeNull()
  })

  it('words the change and the approvals', () => {
    expect(proposedChange('NOT_RECEIVE_FROM')).toBe('Allow receiving a gift from')
    expect(proposedChange('NOT_GIVE_TO')).toBe('Allow giving a gift to')
    expect(approvalsLine({ accepted: 0, declined: 0, pending: 1, expired: 0 })).toBe('0 accepted · 0 declined · 1 pending')
    expect(approvalsLine({ accepted: 1, declined: 1, pending: 0, expired: 2 })).toContain('2 expired')
  })
})

describe('safe external links', () => {
  it('allows https only', () => {
    expect(safeExternalUrl('https://shop.example/item')).toBe('https://shop.example/item')
    expect(safeExternalUrl('http://shop.example')).toBeNull()
    expect(safeExternalUrl('javascript:alert(1)')).toBeNull()
    expect(safeExternalUrl('https://bad host')).toBeNull()
    expect(safeExternalUrl(null)).toBeNull()
  })
})
