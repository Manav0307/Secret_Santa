import { useState, type FormEvent } from 'react'
import { friendlyMessage, isApiError } from '../../api/errors'
import type { ExchangeView } from '../../api/types'
import { usePatchExchange } from '../../api/workspace'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { TextAreaField, TextField } from '../../components/ui/Field'
import { Modal } from '../../components/ui/Modal'
import { useToast } from '../../components/ui/toast'
import {
  buildPatch,
  editableFields,
  initialEditForm,
  type EditErrors,
  type EditField,
  type EditForm,
} from '../../features/workspace/editExchange'
import { zoneAbbreviation } from '../../lib/format'

const LOCKED = 'Locked: its deadline has passed.'
const FIELDS = new Set<string>([
  'name',
  'description',
  'budgetMin',
  'budgetMax',
  'registrationDurationHours',
  'maxParticipants',
  'planningDurationHours',
  'drawAutoStartHours',
  'consentWindowHours',
  'exchangeAt',
])

/** Edit Schedule / Budget (§3.2): PATCH with If-Match; fields lock once their deadline has passed. */
export function EditExchangeModal({
  view,
  timeZone,
  onClose,
}: {
  view: ExchangeView
  timeZone: string
  onClose: () => void
}) {
  const [form, setForm] = useState<EditForm>(() => initialEditForm(view, timeZone))
  const [errors, setErrors] = useState<EditErrors>({})
  const [conflict, setConflict] = useState(false)
  const patch = usePatchExchange(view.id)
  const toast = useToast()
  const editable = editableFields(view)
  const currency = view.budget.currency ?? 'INR'

  const set = (field: EditField) => (e: { target: { value: string } }) => {
    setForm((f) => ({ ...f, [field]: e.target.value }))
    setErrors((prev) => ({ ...prev, [field]: undefined, form: undefined }))
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    setConflict(false)
    const result = buildPatch(form, view, timeZone, editable)
    setErrors(result.errors)
    if (Object.keys(result.errors).length) return
    // `view` is the latest copy: after a conflict it has already been reloaded with the new version.
    patch.mutate(
      { body: result.body, version: view.version },
      {
        onSuccess: () => {
          toast.show('Exchange updated.', 'success')
          onClose()
        },
        onError: (error) => {
          if (isApiError(error, 'VERSION_CONFLICT')) {
            setConflict(true)
            return
          }
          const next: EditErrors = {}
          if (isApiError(error, 'VALIDATION_ERROR')) {
            for (const fe of error.fieldErrors) {
              const field = (fe.field ?? '').replace(/^schedule\./, '')
              if (FIELDS.has(field)) next[field as EditField] = fe.message
            }
          }
          const detailField = isApiError(error) ? (error.details as { field?: string } | null)?.field : undefined
          if (isApiError(error, 'DEADLINE_PASSED') && detailField && FIELDS.has(detailField)) {
            next[detailField as EditField] = LOCKED
          }
          if (!Object.keys(next).length) next.form = friendlyMessage(error)
          setErrors(next)
        },
      },
    )
  }

  const field = (name: EditField) => ({
    value: form[name],
    onChange: set(name),
    disabled: !editable[name] || patch.isPending,
    error: errors[name] ?? null,
  })
  const lockedHint = (name: EditField, hint: string) => (editable[name] ? hint : LOCKED)

  return (
    <Modal
      open
      size="lg"
      title="Edit schedule / budget"
      onClose={onClose}
      dismissible={!patch.isPending}
      footer={
        <>
          <Button variant="outline" onClick={onClose} disabled={patch.isPending}>
            Close
          </Button>
          <Button type="submit" form="edit-exchange-form" loading={patch.isPending}>
            Save changes
          </Button>
        </>
      }
    >
      <form id="edit-exchange-form" noValidate onSubmit={submit} className="flex flex-col gap-gutter-md">
        {conflict ? (
          <Alert variant="warning">
            Someone else changed this exchange while you were editing. The latest version is now loaded — check your
            changes and press Save again.
          </Alert>
        ) : null}
        {errors.form ? <Alert variant="error">{errors.form}</Alert> : null}

        <TextField label="Exchange name" maxLength={100} {...field('name')} />
        <TextAreaField label="Description" rows={2} maxLength={1000} {...field('description')} />

        <div className="grid grid-cols-1 gap-gutter-md sm:grid-cols-2">
          <TextField
            label={`Budget min (${currency})`}
            type="number"
            min={0}
            step="0.01"
            inputMode="decimal"
            hint={lockedHint('budgetMin', 'Until planning ends.')}
            {...field('budgetMin')}
          />
          <TextField
            label={`Budget max (${currency})`}
            type="number"
            min={0}
            step="0.01"
            inputMode="decimal"
            hint={lockedHint('budgetMax', 'Until planning ends.')}
            {...field('budgetMax')}
          />
          <TextField
            label="Registration duration (hours)"
            type="number"
            min={0}
            step="any"
            hint={lockedHint('registrationDurationHours', 'Counted from when the exchange was created.')}
            {...field('registrationDurationHours')}
          />
          <TextField
            label="Max participants"
            type="number"
            min={3}
            max={200}
            step={1}
            hint={lockedHint('maxParticipants', `At least the ${view.counts.joined} who already joined.`)}
            {...field('maxParticipants')}
          />
          <TextField
            label="Planning duration (hours)"
            type="number"
            min={0}
            step="any"
            hint={lockedHint('planningDurationHours', 'Counted from when registration closes.')}
            {...field('planningDurationHours')}
          />
          <TextField
            label="Auto-start draw after (hours)"
            type="number"
            min={0}
            step="any"
            hint={
              editable.drawAutoStartHours
                ? 'Hours after registration closes. At most half of planning.'
                : view.draw?.requested
                  ? 'Locked: the draw has started.'
                  : LOCKED
            }
            {...field('drawAutoStartHours')}
          />
          <TextField
            label="Consent window (hours)"
            type="number"
            min={0}
            step="any"
            hint={lockedHint('consentWindowHours', 'How long people have to answer a consent request.')}
            {...field('consentWindowHours')}
          />
          <TextField
            label={`Gift exchange (${zoneAbbreviation(new Date(), timeZone)})`}
            type="datetime-local"
            hint={lockedHint('exchangeAt', `In the exchange's timezone, ${timeZone}.`)}
            {...field('exchangeAt')}
          />
        </div>
      </form>
    </Modal>
  )
}
