import type { ExchangeView } from '../../api/types'
import { formatDateTime } from '../../lib/format'

export type StepState = 'done' | 'now' | 'upcoming' | 'stopped'

export interface LifecycleStep {
  key: 'registration' | 'planning' | 'purchase' | 'exchange'
  label: string
  state: StepState
  title: string
  detail: string
}

const PLANNING = ['PLANNING', 'DRAW_READY', 'RESOLUTION_PENDING']

function day(iso: string, tz: string): string {
  return formatDateTime(iso, tz, { zone: false }).split(',')[0]
}

function planningTitle(view: ExchangeView): string {
  const v = view.draw?.version
  if (view.status === 'RESOLUTION_PENDING') return 'Resolving a conflict'
  if (view.draw?.recalculating) return v ? `Updating draw v${v}` : 'Updating draw'
  if (view.status === 'DRAW_READY' && v) return `Provisional draw v${v}`
  if (view.draw?.requested) return 'Draw running'
  return 'Waiting for the draw'
}

/** The 4-step stepper (sample 5): Registration → Planning → Purchase → Exchange. */
export function lifecycleSteps(view: ExchangeView, timeZone: string, now: Date = new Date()): LifecycleStep[] {
  const d = view.deadlines
  const s = view.status
  const ended = s === 'CANCELLED' || s === 'DISMISSED'
  const passed = (iso: string) => new Date(iso) <= now

  // For an exchange that ended early, steps that had finished stay done and the rest are stopped.
  const state = (doneWhen: boolean, nowWhen: boolean, deadline: string): StepState => {
    if (ended) return passed(deadline) ? 'done' : 'stopped'
    if (doneWhen) return 'done'
    if (nowWhen) return 'now'
    return 'upcoming'
  }

  const reg = state(s !== 'REGISTRATION', s === 'REGISTRATION', d.registration)
  const plan = state(s === 'FINALIZED' || s === 'COMPLETED', PLANNING.includes(s), d.planning)
  const buy = state(s === 'COMPLETED', s === 'FINALIZED', d.exchangeAt)
  const swap = state(s === 'COMPLETED', false, d.exchangeAt)

  const lockedV = view.draw?.version
  return [
    {
      key: 'registration',
      label: '1. Registration',
      state: reg,
      title: reg === 'now' ? 'Open now' : reg === 'done' ? 'Completed' : reg === 'stopped' ? 'Stopped' : 'Upcoming',
      detail: `${passed(d.registration) ? 'Closed' : 'Closes'} ${day(d.registration, timeZone)}`,
    },
    {
      key: 'planning',
      label: '2. Planning',
      state: plan,
      title:
        plan === 'now'
          ? planningTitle(view)
          : plan === 'done'
            ? lockedV
              ? `Final draw v${lockedV}`
              : 'Completed'
            : plan === 'stopped'
              ? 'Stopped'
              : 'Upcoming',
      detail: `${passed(d.planning) ? 'Ended' : 'Ends'} ${day(d.planning, timeZone)}`,
    },
    {
      key: 'purchase',
      label: '3. Purchase',
      state: buy,
      title: buy === 'now' ? 'Buy your gift' : buy === 'done' ? 'Completed' : buy === 'stopped' ? 'Stopped' : 'Upcoming',
      detail: `${day(d.planning, timeZone)} – ${day(d.exchangeAt, timeZone)}`,
    },
    {
      key: 'exchange',
      label: '4. Exchange',
      state: swap,
      title: formatDateTime(d.exchangeAt, timeZone, { zone: false }),
      detail: swap === 'stopped' ? 'Not happening' : 'Gift swap day',
    },
  ]
}
