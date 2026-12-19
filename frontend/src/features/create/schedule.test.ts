import { describe, expect, it } from 'vitest'
import {
  FAST_RULES,
  initialForm,
  PROD_RULES,
  rulesFor,
  SERVER_FIELDS,
  utcToZonedLocal,
  validateCreate,
  zonedToUtc,
  type CreateForm,
} from './schedule'

const NOW = new Date('2026-12-01T00:00:00Z')
const TZ = 'Asia/Kolkata'

/** A valid prod form: 120h + 96h, exchange 10 days after planning ends. */
function form(overrides: Partial<CreateForm> = {}): CreateForm {
  return { ...initialForm(TZ, NOW), name: 'Office party', ...overrides }
}

const errorsOf = (f: CreateForm, rules = PROD_RULES) => validateCreate(f, rules, NOW).errors

describe('timezone conversion of the exchange date', () => {
  it('reads the wall-clock time in the chosen zone', () => {
    expect(zonedToUtc('2026-12-25T17:30', 'Asia/Kolkata')?.toISOString()).toBe('2026-12-25T12:00:00.000Z')
    expect(zonedToUtc('2026-12-25T17:30', 'America/Los_Angeles')?.toISOString()).toBe('2026-12-26T01:30:00.000Z')
    expect(zonedToUtc('2026-07-01T09:00', 'Europe/London')?.toISOString()).toBe('2026-07-01T08:00:00.000Z')
  })

  it('round-trips and rejects junk', () => {
    expect(utcToZonedLocal(new Date('2026-12-25T12:00:00Z'), 'Asia/Kolkata')).toBe('2026-12-25T17:30')
    expect(zonedToUtc('', TZ)).toBeNull()
    expect(zonedToUtc('25/12/2026', TZ)).toBeNull()
  })

  it('suggests an exchange date after the recommended windows', () => {
    const f = initialForm(TZ, NOW)
    const at = zonedToUtc(f.exchangeLocal, TZ) as Date
    expect((at.getTime() - NOW.getTime()) / 3_600_000).toBeGreaterThanOrEqual(120 + 96 + 120)
    expect(validateCreate({ ...f, name: 'x' }, PROD_RULES, NOW).errors).toEqual({})
  })
})

describe('create form validation (prod rules)', () => {
  it('accepts the defaults and builds the request body', () => {
    const result = validateCreate(form({ budgetMin: '500', budgetMax: '1000', description: '  Be kind  ' }), PROD_RULES, NOW)
    expect(result.errors).toEqual({})
    expect(result.warnings).toEqual([])
    expect(result.body).toMatchObject({
      name: 'Office party',
      description: 'Be kind',
      budgetMin: 500,
      budgetMax: 1000,
      currency: 'INR',
      timezone: TZ,
      schedule: { registrationDurationHours: 120, planningDurationHours: 96, drawAutoStartHours: 24 },
      maxParticipants: 50,
      consentWindowHours: 24,
      organizerParticipates: true,
    })
    expect(result.body?.schedule.exchangeAt).toMatch(/Z$/)
    expect(result.preview?.registrationEnds.toISOString()).toBe('2026-12-06T00:00:00.000Z')
    expect(result.preview?.planningEnds.toISOString()).toBe('2026-12-10T00:00:00.000Z')
  })

  it('leaves optional fields out of the body', () => {
    const body = validateCreate(form(), PROD_RULES, NOW).body
    expect(body).not.toHaveProperty('description')
    expect(body).not.toHaveProperty('budgetMin')
    expect(body).not.toHaveProperty('budgetMax')
  })

  it.each([
    ['name', { name: '  ' }, /name/],
    ['name', { name: 'x'.repeat(101) }, /100/],
    ['description', { description: 'x'.repeat(1001) }, /1000/],
    ['budgetMin', { budgetMin: '-1' }, /0 to 10,000,000/],
    ['budgetMax', { budgetMax: '20000000' }, /0 to 10,000,000/],
    ['budgetMin', { budgetMin: '1.234' }, /2 decimal/],
    ['budgetMax', { budgetMin: '2000', budgetMax: '1000' }, /lower than the minimum/],
    ['registrationHours', { registrationHours: '23' }, /24h and 30 days/],
    ['registrationHours', { registrationHours: '721' }, /24h and 30 days/],
    ['registrationHours', { registrationHours: '' }, /between/],
    ['planningHours', { planningHours: '47' }, /48h and 14 days/],
    ['planningHours', { planningHours: '337' }, /14 days/],
    ['autoStartHours', { autoStartHours: '49' }, /half of the planning/],
    ['autoStartHours', { autoStartHours: '-1' }, /half of the planning/],
    ['consentHours', { consentHours: '0.5' }, /1h and 72h/],
    ['consentHours', { consentHours: '49' }, /half of planning/],
    ['consentHours', { planningHours: '336', autoStartHours: '24', consentHours: '73' }, /72h/],
    ['maxParticipants', { maxParticipants: '2' }, /3 to 200/],
    ['maxParticipants', { maxParticipants: '201' }, /3 to 200/],
    ['maxParticipants', { maxParticipants: '10.5' }, /whole number/],
    ['exchangeLocal', { exchangeLocal: '' }, /Choose the date/],
  ] as const)('%s: %j', (field, overrides, message) => {
    const errors = errorsOf(form(overrides))
    expect(errors[field]).toMatch(message)
  })

  it('needs at least 72 hours between planning end and the exchange', () => {
    // planning ends 2026-12-10T00:00Z = 05:30 IST
    expect(errorsOf(form({ exchangeLocal: '2026-12-13T05:29' })).exchangeLocal).toMatch(/at least 72h after/)
    expect(errorsOf(form({ exchangeLocal: '2026-12-13T05:30' })).exchangeLocal).toBeUndefined()
  })

  it('allows the exchange at most 180 days ahead', () => {
    expect(errorsOf(form({ exchangeLocal: '2027-06-01T05:30' })).exchangeLocal).toMatch(/180 days/)
  })

  it('warns about windows shorter than recommended', () => {
    const { errors, warnings } = validateCreate(
      form({ registrationHours: '48', planningHours: '48', exchangeLocal: '2026-12-08T06:00' }),
      PROD_RULES,
      NOW,
    )
    expect(errors).toEqual({})
    expect(warnings).toEqual([
      'Registration is shorter than the recommended 5 days.',
      'Planning is shorter than the recommended 4 days.',
      'The purchase window is shorter than the recommended 5 days.',
    ])
  })
})

describe('create form validation (dev fast rules)', () => {
  it('is what the dev stage uses', () => {
    expect(rulesFor('dev')).toBe(FAST_RULES)
    expect(rulesFor('prod')).toBe(PROD_RULES)
  })

  it('accepts a demo that runs in minutes', () => {
    const f = form({
      registrationHours: String(2 / 60),
      planningHours: String(2 / 60),
      autoStartHours: '0',
      consentHours: String(1 / 60),
      exchangeLocal: utcToZonedLocal(new Date(NOW.getTime() + 8 * 60_000), TZ),
    })
    expect(validateCreate(f, FAST_RULES, NOW).errors).toEqual({})
    expect(validateCreate(f, PROD_RULES, NOW).errors).toMatchObject({
      registrationHours: expect.any(String),
      planningHours: expect.any(String),
    })
  })

  it('still enforces the fast minimums', () => {
    const errors = errorsOf(form({ registrationHours: '0.01', planningHours: '0.01', consentHours: '0.001' }), FAST_RULES)
    expect(errors.registrationHours).toMatch(/2 min/)
    expect(errors.planningHours).toMatch(/2 min/)
    expect(errors.consentHours).toMatch(/1 min/)
  })
})

describe('server field mapping', () => {
  it('maps the backend validation paths onto form fields', () => {
    expect(SERVER_FIELDS['schedule.exchangeAt']).toBe('exchangeLocal')
    expect(SERVER_FIELDS['schedule.registrationDurationHours']).toBe('registrationHours')
    expect(SERVER_FIELDS.consentWindowHours).toBe('consentHours')
  })
})
