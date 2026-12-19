import type { ExchangeStatus, ExchangeView, PatchExchangeBody } from '../../api/types'
import { utcToZonedLocal, zonedToUtc } from '../create/schedule'

/*
 * Edit Schedule / Budget (design §3.2 PATCH rules). Each field is editable only in certain phases and
 * until its deadline; afterwards it is shown read-only. The server checks everything again.
 */

export type EditField =
  | 'name'
  | 'description'
  | 'budgetMin'
  | 'budgetMax'
  | 'registrationDurationHours'
  | 'maxParticipants'
  | 'planningDurationHours'
  | 'drawAutoStartHours'
  | 'consentWindowHours'
  | 'exchangeAt'

export type EditForm = Record<EditField, string>
export type EditErrors = Partial<Record<EditField | 'form', string>>

const TERMINAL: ExchangeStatus[] = ['COMPLETED', 'CANCELLED', 'DISMISSED']
const UNTIL_PLANNING: ExchangeStatus[] = ['REGISTRATION', 'PLANNING', 'DRAW_READY', 'RESOLUTION_PENDING']

/** Which fields can still change, mirroring the backend's `editable_until` rules. */
export function editableFields(view: ExchangeView, now: Date = new Date()): Record<EditField, boolean> {
  const s = view.status
  const d = view.deadlines
  const before = (iso: string | null) => Boolean(iso) && new Date(iso as string) > now
  const open = !TERMINAL.includes(s)
  const reg = s === 'REGISTRATION' && before(d.registration)
  const plan = UNTIL_PLANNING.includes(s) && before(d.planning)
  return {
    name: open,
    description: open,
    registrationDurationHours: reg,
    maxParticipants: reg,
    planningDurationHours: plan,
    consentWindowHours: plan,
    budgetMin: plan,
    budgetMax: plan,
    exchangeAt: open && before(d.exchangeAt),
    drawAutoStartHours:
      (s === 'REGISTRATION' || s === 'PLANNING') && before(d.drawAutoStartAt) && !view.draw?.requested,
  }
}

const str = (v: number | string | null | undefined) => (v === null || v === undefined ? '' : String(v))

export function initialEditForm(view: ExchangeView, timeZone: string): EditForm {
  return {
    name: view.name,
    description: view.description ?? '',
    budgetMin: str(view.budget.min),
    budgetMax: str(view.budget.max),
    registrationDurationHours: str(view.schedule.registrationDurationHours),
    maxParticipants: str(view.maxParticipants),
    planningDurationHours: str(view.schedule.planningDurationHours),
    drawAutoStartHours: str(view.schedule.drawAutoStartHours),
    consentWindowHours: str(view.consentWindowHours),
    exchangeAt: utcToZonedLocal(new Date(view.deadlines.exchangeAt), timeZone),
  }
}

const NUMERIC: EditField[] = [
  'budgetMin',
  'budgetMax',
  'registrationDurationHours',
  'maxParticipants',
  'planningDurationHours',
  'drawAutoStartHours',
  'consentWindowHours',
]

/**
 * The PATCH body: only fields that are editable and actually changed. Returns field errors for
 * values that can't be sent at all (the schedule rules themselves are left to the server).
 */
export function buildPatch(
  form: EditForm,
  view: ExchangeView,
  timeZone: string,
  editable: Record<EditField, boolean>,
): { body: PatchExchangeBody; errors: EditErrors } {
  const initial = initialEditForm(view, timeZone)
  const body: Record<string, unknown> = {}
  const errors: EditErrors = {}

  for (const field of Object.keys(form) as EditField[]) {
    if (!editable[field] || form[field].trim() === initial[field].trim()) continue
    const raw = form[field].trim()
    if (field === 'name') {
      if (!raw) errors.name = 'Give the exchange a name.'
      else if (raw.length > 100) errors.name = 'Use at most 100 characters.'
      else body.name = raw
    } else if (field === 'description') {
      if (raw.length > 1000) errors.description = 'Use at most 1000 characters.'
      else body.description = raw
    } else if (field === 'exchangeAt') {
      const at = zonedToUtc(raw, timeZone)
      if (!at) errors.exchangeAt = 'Choose a valid date and time.'
      else body.exchangeAt = at.toISOString()
    } else if (NUMERIC.includes(field)) {
      const n = Number(raw)
      if (raw === '' || !Number.isFinite(n) || n < 0) {
        errors[field] = raw === '' ? 'This field can no longer be left empty.' : 'Enter a number of 0 or more.'
      } else if (field === 'maxParticipants' && !Number.isInteger(n)) {
        errors[field] = 'Use a whole number.'
      } else {
        body[field] = n
      }
    }
  }
  if (!Object.keys(errors).length && !Object.keys(body).length) errors.form = 'Nothing has changed yet.'
  return { body: body as PatchExchangeBody, errors }
}
