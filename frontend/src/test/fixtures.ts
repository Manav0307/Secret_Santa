import type { ExchangeStatus, InvitePreview, MyExchange, Notification, NotificationPage } from '../api/types'

const HOUR = 3_600_000

export function iso(offsetHours: number, from: Date = new Date()): string {
  return new Date(from.getTime() + offsetHours * HOUR).toISOString()
}

let seq = 0

export function makeExchange(overrides: Partial<MyExchange> = {}): MyExchange {
  seq += 1
  const status: ExchangeStatus = overrides.status ?? 'REGISTRATION'
  return {
    id: `ex-${seq}`,
    name: `Exchange ${seq}`,
    status,
    phaseLabel: 'Registration',
    role: 'organizer',
    participantId: 'p-me',
    participationStatus: 'active',
    deadlines: {
      registration: iso(48),
      planning: iso(144),
      drawAutoStartAt: iso(72),
      exchangeAt: iso(300),
    },
    counts: { joined: 4, active: 3 },
    budget: { min: 500, max: 1000, currency: 'INR' },
    terminalReason: null,
    ...overrides,
  }
}

export function makeNotification(overrides: Partial<Notification> = {}): Notification {
  seq += 1
  return {
    notificationId: `n-${seq}`,
    kind: 'DRAW_CREATED',
    title: `Notification ${seq}`,
    body: 'Something happened in your exchange.',
    exchangeId: 'ex-1',
    createdAt: iso(-2),
    read: false,
    ...overrides,
  }
}

export function notificationPage(items: Notification[], extra: Partial<NotificationPage> = {}): NotificationPage {
  return {
    items,
    nextCursor: null,
    unreadCount: items.filter((n) => !n.read).length,
    unreadCountCapped: false,
    ...extra,
  }
}

export function makeInvite(overrides: Partial<InvitePreview> = {}): InvitePreview {
  return {
    exchangeId: 'ex-inv',
    name: 'PDEU Friends Christmas Exchange',
    description: 'Secret Santa for our college group.',
    organizerName: 'Robert Evans',
    budget: { min: 500, max: 1000, currency: 'INR' },
    deadlines: {
      registration: '2026-12-20T18:29:00Z',
      planning: '2026-12-24T18:29:00Z',
      drawAutoStartAt: '2026-12-21T18:29:00Z',
      exchangeAt: '2026-12-25T12:00:00Z',
    },
    participantCount: 12,
    maxParticipants: 50,
    canJoin: true,
    cannotJoinReason: null,
    participationStatus: null,
    ...overrides,
  }
}
