import type { ExchangeStatus, ExchangeView } from '../../api/types'
import { formatDateTime } from '../../lib/format'
import { terminalReasonText } from '../exchanges/cardText'

export type TabId = 'overview' | 'participants' | 'wishlist' | 'restrictions' | 'assignment' | 'resolution' | 'incidents'

export interface WorkspaceTab {
  id: TabId
  label: string
  icon: string
}

const COUNTED = ['joined', 'active']
const ENDED_WITHOUT_EXCHANGE: ExchangeStatus[] = ['CANCELLED', 'DISMISSED']

/** The viewer holds a spot (joined or confirmed). */
export function isCountedParticipant(view: ExchangeView): boolean {
  return COUNTED.includes(view.viewer.participationStatus ?? '')
}

/** Incidents exist once assignments are locked (FINALIZED) and stay readable after completion. */
export function incidentsRelevant(view: ExchangeView): boolean {
  return view.status === 'FINALIZED' || view.status === 'COMPLETED'
}

/**
 * The tabs that apply to this viewer in this phase (sample 5's 7 tabs, minus those that can't apply).
 * - Wishlist and Restrictions: people holding a spot.
 * - Assignment: confirmed participants, unless the exchange ended without a gift exchange.
 * - Resolution: only while a restriction conflict is being resolved.
 * - Incidents & Audit: incidents from FINALIZED on; the audit trail for the organizer at any time.
 */
export function visibleTabs(view: ExchangeView): WorkspaceTab[] {
  const tabs: WorkspaceTab[] = [
    { id: 'overview', label: 'Overview', icon: 'dashboard' },
    { id: 'participants', label: 'Participants', icon: 'group' },
  ]
  if (isCountedParticipant(view)) {
    tabs.push({ id: 'wishlist', label: 'My Wishlist', icon: 'checklist' })
    tabs.push({ id: 'restrictions', label: 'My Restrictions', icon: 'block' })
  }
  if (view.viewer.participationStatus === 'active' && !ENDED_WITHOUT_EXCHANGE.includes(view.status)) {
    tabs.push({ id: 'assignment', label: 'My Assignment', icon: 'card_giftcard' })
  }
  if (view.status === 'RESOLUTION_PENDING') {
    tabs.push({ id: 'resolution', label: 'Resolution', icon: 'balance' })
  }
  const incidents = incidentsRelevant(view)
  const audit = view.viewer.isOrganizer
  if (incidents || audit) {
    const label = incidents && audit ? 'Incidents & Audit' : incidents ? 'Incidents' : 'Audit Trail'
    tabs.push({ id: 'incidents', label, icon: 'policy' })
  }
  return tabs
}

/** The `?tab=` value if that tab is visible, else Overview. */
export function resolveTab(view: ExchangeView, requested: string | null): TabId {
  const tabs = visibleTabs(view)
  return tabs.find((t) => t.id === requested)?.id ?? 'overview'
}

export interface Banner {
  variant: 'info' | 'warning' | 'success' | 'error'
  icon: string
  text: string
  pulse?: boolean
}

/** One banner per status (sample 5's texts and colours; the other four in the same style). */
export function statusBanner(view: ExchangeView, timeZone: string): Banner {
  const d = view.deadlines
  const at = (iso: string) => formatDateTime(iso, timeZone)
  switch (view.status) {
    case 'REGISTRATION':
      return {
        variant: 'info',
        icon: 'how_to_reg',
        text: `Registration is open until ${at(d.registration)}. Confirm your spot and add your wishlist and restrictions before it closes.`,
      }
    case 'PLANNING':
      if (view.draw?.requested) {
        return {
          variant: 'info',
          icon: 'autorenew',
          text: 'Registration closed — The draw is running. This page updates automatically.',
        }
      }
      return {
        variant: 'info',
        icon: 'schedule',
        text: d.drawAutoStartAt
          ? `Registration closed — The draw starts automatically ${at(d.drawAutoStartAt)}, or earlier if the organizer starts it.`
          : 'Registration closed — Waiting for the organizer to start the draw.',
      }
    case 'DRAW_READY':
      if (view.draw?.recalculating) {
        return {
          variant: 'warning',
          icon: 'autorenew',
          text: 'Someone withdrew — The draw is being updated. Do not purchase yet.',
          pulse: true,
        }
      }
      return {
        variant: 'warning',
        icon: 'warning',
        text: 'Assignment is provisional and may change if someone withdraws. Do not purchase yet.',
      }
    case 'RESOLUTION_PENDING':
      return {
        variant: 'warning',
        icon: 'balance',
        text: 'Resolution pending — Automated restriction resolution is active. Purchasing is paused until a valid draw is approved.',
        pulse: true,
      }
    case 'FINALIZED':
      return {
        variant: 'success',
        icon: 'verified',
        text: `Draw finalized — Assignments are locked. You may purchase and wrap your gift before ${at(d.exchangeAt)}.`,
      }
    case 'COMPLETED':
      return { variant: 'success', icon: 'celebration', text: 'Exchange completed — Thanks for taking part!' }
    case 'CANCELLED':
      return {
        variant: 'error',
        icon: 'cancel',
        text: `Exchange cancelled (${terminalReasonText(view)}) — Do not purchase or dispatch gifts.`,
      }
    case 'DISMISSED':
    default:
      return {
        variant: 'error',
        icon: 'cancel',
        text: view.terminalReason
          ? `Exchange dismissed (${terminalReasonText(view)}) — Do not purchase or dispatch gifts.`
          : 'Exchange dismissed — Do not purchase or dispatch gifts.',
      }
  }
}
