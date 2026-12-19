import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router'
import { friendlyMessage, isApiError } from '../api/errors'
import { useCreateExchange } from '../api/exchanges'
import { Alert } from '../components/ui/Alert'
import { Button } from '../components/ui/Button'
import { CheckboxCard, SelectField, TextAreaField, TextField } from '../components/ui/Field'
import { Icon } from '../components/ui/Icon'
import { config, LIMITS } from '../config'
import {
  initialForm,
  rulesFor,
  SERVER_FIELDS,
  validateCreate,
  type CreateForm,
  type FormErrors,
  type FormField,
  type SchedulePreview,
} from '../features/create/schedule'
import { useViewerTimeZone } from '../features/viewerTimeZone'
import { CURRENCIES, formatDateTime, formatHours, formatSpan } from '../lib/format'
import { timeZoneOptions } from '../lib/timezones'

const SECTION = 'flex flex-col gap-gutter-md rounded-md border border-light-outline-variant bg-light-surface-container-lowest p-gutter-lg'
const SCHEDULE_FIELDS: FormField[] = ['registrationHours', 'planningHours', 'exchangeLocal', 'autoStartHours', 'consentHours']

export interface CreatedState {
  created: { warnings: string[] }
}

/** Create New Exchange (sample 3; design §3.2). */
export function CreateExchangePage() {
  const timeZone = useViewerTimeZone()
  const rules = rulesFor(config.stage)
  const [form, setForm] = useState<CreateForm>(() => initialForm(timeZone))
  const [touched, setTouched] = useState<Set<FormField>>(() => new Set())
  const [submitted, setSubmitted] = useState(false)
  const [serverErrors, setServerErrors] = useState<FormErrors>({})
  const [now, setNow] = useState(() => new Date())
  const create = useCreateExchange()
  const navigate = useNavigate()
  const zones = useMemo(() => timeZoneOptions([timeZone]), [timeZone])

  // The preview counts from "now", so keep it fresh while the form is open.
  useEffect(() => {
    const id = window.setInterval(() => setNow(new Date()), 30_000)
    return () => window.clearInterval(id)
  }, [])

  const result = validateCreate(form, rules, now)
  const errorFor = (field: FormField): string | null =>
    serverErrors[field] ?? (submitted || touched.has(field) ? (result.errors[field] ?? null) : null)

  function set<K extends FormField>(field: K, value: CreateForm[K]) {
    setForm((f) => ({ ...f, [field]: value }))
    setTouched((t) => new Set(t).add(field))
    if (serverErrors[field] || serverErrors.form) {
      setServerErrors(({ [field]: _gone, form: _formGone, ...rest }) => rest)
    }
  }

  const bind = (field: Exclude<FormField, 'participates'>) => ({
    value: form[field],
    onChange: (e: { target: { value: string } }) => set(field, e.target.value),
    onBlur: () => setTouched((t) => new Set(t).add(field)),
    error: errorFor(field),
  })

  function submit(e: FormEvent) {
    e.preventDefault()
    setSubmitted(true)
    const fresh = validateCreate(form, rules, new Date())
    if (!fresh.body) return
    create.mutate(fresh.body, {
      onSuccess: (res) => {
        const state: CreatedState = { created: { warnings: res.warnings } }
        void navigate(`/exchanges/${res.id}`, { state })
      },
      onError: (err) => {
        if (isApiError(err, 'VALIDATION_ERROR') && err.fieldErrors.length) {
          const mapped: FormErrors = {}
          for (const f of err.fieldErrors) {
            const field = f.field ? SERVER_FIELDS[f.field] : undefined
            if (field) mapped[field] = sentence(f.message)
            else mapped.form = sentence(f.message)
          }
          setServerErrors(mapped)
        }
      },
    })
  }

  const hasErrors = Object.keys(result.errors).length > 0
  const scheduleErrors = SCHEDULE_FIELDS.filter((f) => result.errors[f] || serverErrors[f])
  const formAlert = create.isError
    ? isApiError(create.error, 'VALIDATION_ERROR') && create.error.fieldErrors.length
      ? (serverErrors.form ?? 'Some details are not valid. Please check the highlighted fields.')
      : friendlyMessage(create.error)
    : submitted && hasErrors
      ? 'Please fix the highlighted fields.'
      : null

  return (
    <>
      <div className="flex flex-col gap-gutter-xs">
        <Link
          to="/"
          className="inline-flex items-center gap-1 self-start font-label text-label-lg text-gold-container hover:underline"
        >
          <Icon name="arrow_back" className="text-[18px]" />
          <span>Back to My Exchanges</span>
        </Link>
        <h1 className="font-headline text-display-lg-mobile text-light-on-primary lg:text-display-lg">Create New Exchange</h1>
        <p className="max-w-prose font-body text-body-lg text-light-on-primary-container">
          Configure your group&apos;s budget, phase schedule, and privacy rules. An invite link will be generated
          immediately on creation.
        </p>
      </div>

      <form onSubmit={submit} noValidate className="grid grid-cols-1 items-start gap-gutter-xl lg:grid-cols-12">
        <div className="flex flex-col gap-gutter-lg lg:col-span-8">
          {formAlert ? (
            <Alert variant={isApiError(create.error, 'USER_LIMIT_REACHED') ? 'warning' : 'error'}>{formAlert}</Alert>
          ) : null}

          <section className={SECTION} aria-labelledby="sec-details">
            <h2 id="sec-details" className="font-headline text-headline-md text-light-on-surface">
              1. Exchange Details
            </h2>
            <TextField label="Exchange name" maxLength={100} required {...bind('name')} />
            <TextAreaField
              label="Description (optional)"
              rows={2}
              maxLength={1000}
              placeholder="Add gift theme, meetup spot, or wrapping instructions..."
              {...bind('description')}
            />
            <div className="grid grid-cols-1 gap-gutter-md sm:grid-cols-3">
              <TextField label="Budget min" type="number" min={0} step="any" inputMode="decimal" className="tabular-nums" {...bind('budgetMin')} />
              <TextField label="Budget max" type="number" min={0} step="any" inputMode="decimal" className="tabular-nums" {...bind('budgetMax')} />
              <SelectField label="Currency" {...bind('currency')}>
                {CURRENCIES.map((c) => (
                  <option key={c.code} value={c.code}>
                    {c.label}
                  </option>
                ))}
              </SelectField>
            </div>
          </section>

          <section className={SECTION} aria-labelledby="sec-schedule">
            <h2 id="sec-schedule" className="font-headline text-headline-md text-light-on-surface">
              2. Phase Schedule &amp; Deadlines
            </h2>
            {config.stage === 'dev' ? (
              <Alert variant="info" icon="bolt">
                Dev mode: short durations (from {formatHours(rules.regMinH)}) are allowed so a demo runs in minutes.
              </Alert>
            ) : null}
            <SelectField label="Exchange timezone" hint="The exchange date below is in this timezone." {...bind('timezone')}>
              {zones.map((z) => (
                <option key={z.value} value={z.value}>
                  {z.label}
                </option>
              ))}
            </SelectField>
            <div className="grid grid-cols-1 gap-gutter-md sm:grid-cols-2">
              <TextField
                label="Registration duration (hours)"
                type="number"
                step="any"
                inputMode="decimal"
                className="tabular-nums"
                hint={`${formatHours(rules.regMinH)} – 30 days (default: 120h / 5 days)`}
                {...bind('registrationHours')}
              />
              <TextField
                label="Planning duration (hours)"
                type="number"
                step="any"
                inputMode="decimal"
                className="tabular-nums"
                hint={`${formatHours(rules.planMinH)} – 14 days (default: 96h / 4 days)`}
                {...bind('planningHours')}
              />
              <TextField
                label="Gift-exchange date & time"
                type="datetime-local"
                className="tabular-nums"
                hint={`At least ${formatHours(rules.purchaseMinH)} after planning ends.`}
                {...bind('exchangeLocal')}
              />
              <TextField
                label="Auto-start draw delay (hours)"
                type="number"
                step="any"
                min={0}
                inputMode="decimal"
                className="tabular-nums"
                hint="0 = start immediately after registration closes."
                {...bind('autoStartHours')}
              />
            </div>
          </section>

          <section className={SECTION} aria-labelledby="sec-rules">
            <h2 id="sec-rules" className="font-headline text-headline-md text-light-on-surface">
              3. Group Rules &amp; Participation
            </h2>
            <div className="grid grid-cols-1 gap-gutter-md sm:grid-cols-3">
              <TextField
                label="Max participants"
                type="number"
                min={3}
                max={200}
                step={1}
                inputMode="numeric"
                className="tabular-nums"
                hint="Min 3 fixed · Max 200"
                {...bind('maxParticipants')}
              />
              <TextField
                label="Consent window (hours)"
                type="number"
                step="any"
                inputMode="decimal"
                className="tabular-nums"
                hint={`${formatHours(rules.consentMinH)} – 72h (≤ half of planning)`}
                {...bind('consentHours')}
              />
              <div className="flex flex-col gap-gutter-xs">
                <span className="font-label text-label-lg text-light-on-surface">Max restrictions / person</span>
                <div className="rounded border border-light-outline-variant bg-light-surface-container-low px-gutter-md py-gutter-sm font-mono text-mono-md text-light-on-surface">
                  {LIMITS.restrictionsPerPerson} (fixed)
                </div>
                <span className="font-body text-body-md text-light-on-surface-variant">Platform-enforced cap.</span>
              </div>
            </div>
            <CheckboxCard
              label="I am also participating in this exchange"
              description="Include me in the Secret Santa draw, wishlist, and restrictions. You still never see anyone else's assignment."
              checked={form.participates}
              onChange={(e) => set('participates', e.target.checked)}
            />
          </section>
        </div>

        <aside
          aria-labelledby="sec-preview"
          className="flex flex-col gap-gutter-md rounded-md border border-light-outline-variant bg-light-surface-container-lowest p-gutter-lg lg:sticky lg:top-24 lg:col-span-4"
        >
          <h2 id="sec-preview" className="font-headline text-headline-md text-light-on-surface">
            Schedule Preview
          </h2>
          <PreviewTimeline preview={result.preview} timeZone={form.timezone} />
          <PreviewStatus
            scheduleErrors={scheduleErrors.length > 0}
            warnings={result.warnings}
            purchaseMinH={rules.purchaseMinH}
          />
          <Button type="submit" variant="secondary" icon="celebration" fullWidth loading={create.isPending}>
            Create Exchange &amp; Get Invite
          </Button>
        </aside>
      </form>
    </>
  )
}

function sentence(message: string): string {
  const m = message.trim()
  if (!m) return m
  const s = m[0].toUpperCase() + m.slice(1)
  return /[.!?]$/.test(s) ? s : `${s}.`
}

function Phase({ label, tone, title, children }: { label: string; tone: string; title: string; children: ReactNode }) {
  return (
    <li className="flex flex-col gap-0.5">
      <span className={`font-label text-label-sm ${tone}`}>{label}</span>
      <span className="font-title text-title-md text-light-on-surface">{title}</span>
      <span className="font-body text-body-md text-light-on-surface-variant">{children}</span>
    </li>
  )
}

function PreviewTimeline({ preview, timeZone }: { preview: SchedulePreview | null; timeZone: string }) {
  const dt = (d: Date) => formatDateTime(d, timeZone)
  return (
    <ol className="flex flex-col gap-gutter-md border-l-2 border-light-primary/30 pl-gutter-md" aria-live="polite">
      <Phase label="PHASE 1 · REGISTRATION" tone="text-light-primary" title={preview ? `Closes ${dt(preview.registrationEnds)}` : 'Closes —'}>
        Joining, wishlists, restrictions
      </Phase>
      <Phase label="PHASE 2 · PLANNING" tone="text-warning" title={preview ? `Ends ${dt(preview.planningEnds)}` : 'Ends —'}>
        {preview ? `Auto-draw starts ${dt(preview.autoStartAt)}. ` : ''}Provisional draw, withdrawals, resolution
      </Phase>
      <Phase
        label="PHASE 3 · PURCHASE & EXCHANGE"
        tone="text-success"
        title={preview ? `Gift exchange ${dt(preview.exchangeAt)}` : 'Gift exchange —'}
      >
        {preview && preview.purchaseHours > 0
          ? `Purchase window: ${formatSpan(preview.purchaseHours * 3_600_000)}. Assignments locked; purchasing open`
          : 'Assignments locked; purchasing open'}
      </Phase>
    </ol>
  )
}

function PreviewStatus({
  scheduleErrors,
  warnings,
  purchaseMinH,
}: {
  scheduleErrors: boolean
  warnings: string[]
  purchaseMinH: number
}) {
  if (scheduleErrors) {
    return (
      <Alert variant="error" icon="error">
        Some schedule rules aren&apos;t met yet. Check the highlighted fields.
      </Alert>
    )
  }
  if (warnings.length) {
    return (
      <Alert variant="warning">
        <ul className="flex flex-col gap-0.5">
          {warnings.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      </Alert>
    )
  }
  return (
    <Alert variant="success" icon="check_circle">
      All schedule rules satisfied (≥ {formatHours(purchaseMinH)} purchase window).
    </Alert>
  )
}
