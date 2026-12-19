import { useState, type FormEvent } from 'react'
import { friendlyMessage } from '../../api/errors'
import type { RestrictionDirection } from '../../api/types'
import { useAddRestriction, useDeleteRestriction, useParticipants, useRestrictions } from '../../api/workspace'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { Skeleton } from '../../components/ui/Feedback'
import { SelectField } from '../../components/ui/Field'
import { useToast } from '../../components/ui/toast'
import { LIMITS } from '../../config'
import { directionSentence, DIRECTIONS, pickerOptions, slotsLeft } from '../../features/workspace/restrictions'
import { cn } from '../../lib/cn'
import { Pill } from './Pill'
import { RESTRICTION_TONES } from './pillTones'
import type { TabProps } from './types'

/** My Restrictions (§3.5): only my own, at most 3, editable during registration. */
export function RestrictionsTab({ view }: TabProps) {
  const restrictions = useRestrictions(view.id)
  const editable = view.viewer.can.editRestrictions
  const participants = useParticipants(view.id)
  const remove = useDeleteRestriction(view.id)
  const toast = useToast()
  const [warnings, setWarnings] = useState<string[]>([])

  if (restrictions.isPending) return <Skeleton className="h-64 rounded-md bg-light-surface-container-lowest/70" />
  if (restrictions.isError) return <Alert variant="error">{friendlyMessage(restrictions.error)}</Alert>

  const list = restrictions.data.restrictions
  const limit = restrictions.data.limit ?? LIMITS.restrictionsPerPerson
  const left = slotsLeft(list, limit)

  return (
    <div className="grid grid-cols-1 items-start gap-gutter-lg lg:grid-cols-12">
      <div className={cn('flex flex-col gap-gutter-md', editable ? 'lg:col-span-7' : 'lg:col-span-12')}>
        <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
          <h2 className="font-headline text-headline-md text-light-on-primary">
            My Restrictions ({list.length} / {limit} max)
          </h2>
          <span className="font-body text-body-md text-light-on-primary-container">Editable during Registration only</span>
        </div>

        {editable ? (
          <Alert variant="warning" icon="info">
            <strong>Heads up:</strong> Adding too many restrictions in a small group may make a valid draw impossible and
            trigger automated consent requests.
          </Alert>
        ) : (
          <Alert variant="info" icon="lock">
            Restrictions can only be changed during registration.
          </Alert>
        )}

        {warnings.length ? (
          <Alert variant="warning">
            <ul className="flex flex-col gap-1">
              {warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          </Alert>
        ) : null}

        {list.length === 0 ? (
          <p className="rounded-md border border-dashed border-light-outline-variant bg-light-surface-container-lowest p-gutter-lg text-center font-body text-body-md text-light-on-surface-variant">
            You have no restrictions. Most people don't need any.
          </p>
        ) : (
          <ul className="flex flex-col gap-gutter-md" aria-label="My restrictions">
            {list.map((r) => (
              <li
                key={r.restrictionId}
                className="flex flex-wrap items-center justify-between gap-gutter-md rounded-md border border-light-outline-variant bg-light-surface-container-lowest p-gutter-md"
              >
                <div className="flex flex-col gap-0.5">
                  <div className="flex flex-wrap items-center gap-gutter-xs">
                    <Pill tone={RESTRICTION_TONES[r.status] ?? 'neutral'}>{r.status}</Pill>
                    <span className="font-label text-label-sm text-light-on-surface-variant">{r.direction}</span>
                  </div>
                  <p className="font-title text-title-md text-light-on-surface">
                    {directionSentence(r.direction)} <strong>{r.otherDisplayName ?? 'a former participant'}</strong>
                  </p>
                </div>
                {editable ? (
                  <Button
                    variant="danger"
                    size="sm"
                    disabled={remove.isPending}
                    aria-label={`Remove restriction for ${r.otherDisplayName ?? 'this person'}`}
                    onClick={() =>
                      remove.mutate(r.restrictionId, {
                        onSuccess: () => {
                          setWarnings([])
                          toast.show('Restriction removed.', 'success')
                        },
                        onError: (error) => toast.show(friendlyMessage(error), 'error'),
                      })
                    }
                  >
                    Remove
                  </Button>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </div>

      {editable ? (
        <aside className="lg:col-span-5">
          <AddRestrictionForm
            exchangeId={view.id}
            left={left}
            participantsLoading={participants.isPending}
            options={(direction) => pickerOptions(participants.data ?? [], list, direction)}
            onAdded={setWarnings}
          />
        </aside>
      ) : null}
    </div>
  )
}

function AddRestrictionForm({
  exchangeId,
  left,
  participantsLoading,
  options,
  onAdded,
}: {
  exchangeId: string
  left: number
  participantsLoading: boolean
  options: (direction: RestrictionDirection) => { participantId: string; displayName: string }[]
  onAdded: (warnings: string[]) => void
}) {
  const [direction, setDirection] = useState<RestrictionDirection>('NOT_RECEIVE_FROM')
  const [other, setOther] = useState('')
  const [error, setError] = useState<string | null>(null)
  const add = useAddRestriction(exchangeId)
  const toast = useToast()
  const choices = options(direction)
  const selected = choices.some((c) => c.participantId === other) ? other : ''

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!selected) {
      setError('Choose a participant.')
      return
    }
    setError(null)
    add.mutate(
      { otherParticipantId: selected, direction },
      {
        onSuccess: (result) => {
          setOther('')
          onAdded(result.warnings ?? [])
          toast.show('Restriction added.', 'success')
        },
        onError: (err) => setError(friendlyMessage(err)),
      },
    )
  }

  return (
    <Card as="section">
      <h3 className="font-headline text-headline-md text-light-on-surface">Add a Restriction</h3>
      <form noValidate onSubmit={submit} className="flex flex-col gap-gutter-md">
        <fieldset className="flex flex-col gap-gutter-xs" disabled={left === 0}>
          <legend className="mb-1 font-label text-label-lg text-light-on-surface">Restriction direction</legend>
          {DIRECTIONS.map((d) => (
            <label
              key={d.value}
              className={cn(
                'flex cursor-pointer items-start gap-gutter-sm rounded border p-gutter-sm',
                direction === d.value
                  ? 'border-light-primary bg-light-surface-container-low'
                  : 'border-light-outline-variant bg-light-surface-container-low',
              )}
            >
              <input
                type="radio"
                name="direction"
                value={d.value}
                checked={direction === d.value}
                onChange={() => setDirection(d.value)}
                className="mt-1 text-light-primary focus:ring-light-primary"
              />
              <span className="font-body text-body-md">
                <strong>{d.title}</strong>
                <br />
                <span className="text-light-on-surface-variant">{d.help}</span>
              </span>
            </label>
          ))}
        </fieldset>

        <SelectField
          label="Participant"
          value={selected}
          onChange={(e) => {
            setOther(e.target.value)
            setError(null)
          }}
          disabled={left === 0 || participantsLoading}
          error={error}
          hint={choices.length === 0 && !participantsLoading ? 'Nobody else can be chosen for this direction.' : undefined}
        >
          <option value="">Select a participant...</option>
          {choices.map((p) => (
            <option key={p.participantId} value={p.participantId}>
              {p.displayName}
            </option>
          ))}
        </SelectField>

        <Button type="submit" loading={add.isPending} disabled={left === 0}>
          {left === 0 ? 'No slots left' : `Add Restriction (${left} ${left === 1 ? 'slot' : 'slots'} left)`}
        </Button>
      </form>
    </Card>
  )
}
