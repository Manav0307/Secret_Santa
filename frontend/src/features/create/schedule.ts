import { formatInTimeZone, fromZonedTime } from 'date-fns-tz'
import type { CreateExchangeBody } from '../../api/types'
import type { Stage } from '../../config'
import { formatHours } from '../../lib/format'

/**
 * Client copy of the backend's schedule rules (backend/layers/common/santa/schedule.py, design §3.2).
 * They only give early feedback: the server checks everything again and stays the authority.
 */
export interface ScheduleRules {
  regMinH: number
  planMinH: number
  purchaseMinH: number
  consentMinH: number
  regMaxH: number
  planMaxH: number
  consentMaxH: number
  exchangeMaxDays: number
  minParticipants: number
  maxParticipants: number
  recommendedRegH: number
  recommendedPlanH: number
  recommendedPurchaseH: number
}

const COMMON = {
  regMaxH: 30 * 24,
  planMaxH: 14 * 24,
  consentMaxH: 72,
  exchangeMaxDays: 180,
  minParticipants: 3,
  maxParticipants: 200,
  recommendedRegH: 5 * 24,
  recommendedPlanH: 4 * 24,
  recommendedPurchaseH: 5 * 24,
}

export const PROD_RULES: ScheduleRules = { ...COMMON, regMinH: 24, planMinH: 48, purchaseMinH: 72, consentMinH: 1 }

/** dev only: 2 min registration, 2 min planning, 3 min purchase, so a demo runs in minutes. */
export const FAST_RULES: ScheduleRules = {
  ...COMMON,
  regMinH: 2 / 60,
  planMinH: 2 / 60,
  purchaseMinH: 3 / 60,
  consentMinH: 1 / 60,
}

export function rulesFor(stage: Stage): ScheduleRules {
  return stage === 'dev' ? FAST_RULES : PROD_RULES
}

export interface CreateForm {
  name: string
  description: string
  budgetMin: string
  budgetMax: string
  currency: string
  timezone: string
  registrationHours: string
  planningHours: string
  /** "YYYY-MM-DDTHH:mm" wall-clock time in `timezone` (a datetime-local value). */
  exchangeLocal: string
  autoStartHours: string
  maxParticipants: string
  consentHours: string
  participates: boolean
}

export type FormField = keyof CreateForm
export type FormErrors = Partial<Record<FormField | 'form', string>>

export interface SchedulePreview {
  registrationEnds: Date
  planningEnds: Date
  autoStartAt: Date
  exchangeAt: Date
  purchaseHours: number
}

export interface Validation {
  errors: FormErrors
  warnings: string[]
  preview: SchedulePreview | null
  body: CreateExchangeBody | null
}

const HOUR = 3_600_000
const LOCAL_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/

/** Wall-clock time in a zone -> UTC instant (null when the text isn't a valid date-time). */
export function zonedToUtc(local: string, timeZone: string): Date | null {
  if (!LOCAL_RE.test(local)) return null
  try {
    const date = fromZonedTime(local, timeZone)
    return Number.isNaN(date.getTime()) ? null : date
  } catch {
    return null
  }
}

/** UTC instant -> "YYYY-MM-DDTHH:mm" in a zone, for the datetime-local input. */
export function utcToZonedLocal(date: Date, timeZone: string): string {
  return formatInTimeZone(date, timeZone, "yyyy-MM-dd'T'HH:mm")
}

/** Suggested exchange time: after the recommended windows, on the next whole hour. */
export function defaultExchangeLocal(timeZone: string, now: Date, regH: number, planH: number, purchaseH: number) {
  const at = new Date(now.getTime() + (regH + planH + purchaseH) * HOUR)
  at.setUTCMinutes(0, 0, 0)
  return utcToZonedLocal(new Date(at.getTime() + HOUR), timeZone)
}

export function initialForm(timeZone: string, now: Date = new Date()): CreateForm {
  return {
    name: '',
    description: '',
    budgetMin: '',
    budgetMax: '',
    currency: 'INR',
    timezone: timeZone,
    registrationHours: '120',
    planningHours: '96',
    exchangeLocal: defaultExchangeLocal(timeZone, now, 120, 96, 120),
    autoStartHours: '24',
    maxParticipants: '50',
    consentHours: '24',
    participates: true,
  }
}

function num(value: string): number | null {
  if (value.trim() === '') return null
  const n = Number(value)
  return Number.isFinite(n) ? n : null
}

/** Checks the form against the rules and computes the live schedule preview from `now`. */
export function validateCreate(form: CreateForm, rules: ScheduleRules, now: Date = new Date()): Validation {
  const errors: FormErrors = {}
  const warnings: string[] = []

  const name = form.name.trim()
  if (!name) errors.name = 'Give the exchange a name.'
  else if (name.length > 100) errors.name = 'Use at most 100 characters.'
  if (form.description.length > 1000) errors.description = 'Use at most 1000 characters.'

  const bMin = num(form.budgetMin)
  const bMax = num(form.budgetMax)
  for (const [field, value, raw] of [
    ['budgetMin', bMin, form.budgetMin],
    ['budgetMax', bMax, form.budgetMax],
  ] as const) {
    if (raw.trim() === '') continue
    if (value === null || value < 0 || value > 10_000_000) errors[field] = 'Enter an amount from 0 to 10,000,000.'
    else if (Math.round(value * 100) !== value * 100) errors[field] = 'Use at most 2 decimal places.'
  }
  if (bMin !== null && bMax !== null && !errors.budgetMin && !errors.budgetMax && bMin > bMax) {
    errors.budgetMax = 'The maximum must not be lower than the minimum.'
  }

  const reg = num(form.registrationHours)
  const plan = num(form.planningHours)
  const auto = num(form.autoStartHours)
  const consent = num(form.consentHours)
  const max = num(form.maxParticipants)

  if (reg === null || reg < rules.regMinH || reg > rules.regMaxH) {
    errors.registrationHours = `Must be between ${formatHours(rules.regMinH)} and ${formatHours(rules.regMaxH)}.`
  }
  if (plan === null || plan < rules.planMinH || plan > rules.planMaxH) {
    errors.planningHours = `Must be between ${formatHours(rules.planMinH)} and ${formatHours(rules.planMaxH)}.`
  }
  const half = plan !== null ? plan / 2 : null
  if (auto === null || auto < 0 || (half !== null && auto > half)) {
    errors.autoStartHours = 'Must be between 0 and half of the planning duration.'
  }
  const consentCap = Math.min(rules.consentMaxH, half ?? rules.consentMaxH)
  if (consent === null || consent < rules.consentMinH || consent > consentCap) {
    errors.consentHours = `Must be between ${formatHours(rules.consentMinH)} and ${formatHours(rules.consentMaxH)}, and at most half of planning.`
  }
  if (max === null || !Number.isInteger(max) || max < rules.minParticipants || max > rules.maxParticipants) {
    errors.maxParticipants = `Must be a whole number from ${rules.minParticipants} to ${rules.maxParticipants}.`
  }

  let preview: SchedulePreview | null = null
  const exchangeAt = zonedToUtc(form.exchangeLocal, form.timezone)
  if (!exchangeAt) {
    errors.exchangeLocal = 'Choose the date and time of the gift exchange.'
  } else if (reg !== null && plan !== null && !errors.registrationHours && !errors.planningHours) {
    const registrationEnds = new Date(now.getTime() + reg * HOUR)
    const planningEnds = new Date(registrationEnds.getTime() + plan * HOUR)
    const autoStartAt = new Date(registrationEnds.getTime() + (auto ?? 0) * HOUR)
    const purchaseHours = (exchangeAt.getTime() - planningEnds.getTime()) / HOUR
    preview = { registrationEnds, planningEnds, autoStartAt, exchangeAt, purchaseHours }

    if (purchaseHours < rules.purchaseMinH) {
      errors.exchangeLocal = `Must be at least ${formatHours(rules.purchaseMinH)} after planning ends.`
    } else if (exchangeAt.getTime() > now.getTime() + rules.exchangeMaxDays * 24 * HOUR) {
      errors.exchangeLocal = `Must be at most ${rules.exchangeMaxDays} days from now.`
    }
    if (reg < rules.recommendedRegH) {
      warnings.push(`Registration is shorter than the recommended ${formatHours(rules.recommendedRegH)}.`)
    }
    if (plan < rules.recommendedPlanH) {
      warnings.push(`Planning is shorter than the recommended ${formatHours(rules.recommendedPlanH)}.`)
    }
    if (purchaseHours >= rules.purchaseMinH && purchaseHours < rules.recommendedPurchaseH) {
      warnings.push(`The purchase window is shorter than the recommended ${formatHours(rules.recommendedPurchaseH)}.`)
    }
  }

  const ok = Object.keys(errors).length === 0
  const body: CreateExchangeBody | null =
    ok && exchangeAt
      ? {
          name,
          ...(form.description.trim() ? { description: form.description.trim() } : {}),
          ...(bMin !== null ? { budgetMin: bMin } : {}),
          ...(bMax !== null ? { budgetMax: bMax } : {}),
          currency: form.currency,
          timezone: form.timezone,
          schedule: {
            registrationDurationHours: reg as number,
            planningDurationHours: plan as number,
            exchangeAt: exchangeAt.toISOString(),
            drawAutoStartHours: auto as number,
          },
          maxParticipants: max as number,
          consentWindowHours: consent as number,
          organizerParticipates: form.participates,
        }
      : null

  return { errors, warnings, preview, body }
}

/** Maps the server's VALIDATION_ERROR field paths onto form fields. */
export const SERVER_FIELDS: Record<string, FormField> = {
  name: 'name',
  description: 'description',
  budgetMin: 'budgetMin',
  budgetMax: 'budgetMax',
  currency: 'currency',
  timezone: 'timezone',
  'schedule.registrationDurationHours': 'registrationHours',
  'schedule.planningDurationHours': 'planningHours',
  'schedule.exchangeAt': 'exchangeLocal',
  'schedule.drawAutoStartHours': 'autoStartHours',
  maxParticipants: 'maxParticipants',
  consentWindowHours: 'consentHours',
}
