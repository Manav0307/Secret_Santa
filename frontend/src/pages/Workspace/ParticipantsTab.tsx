import { useState } from 'react'
import { friendlyMessage } from '../../api/errors'
import type { Participant } from '../../api/types'
import { useParticipants, useRemoveParticipant } from '../../api/workspace'
import { Alert } from '../../components/ui/Alert'
import { ConfirmDialog } from '../../components/ui/ConfirmDialog'
import { Skeleton } from '../../components/ui/Feedback'
import { useToast } from '../../components/ui/toast'
import { cn } from '../../lib/cn'
import { Pill } from './Pill'
import { PARTICIPATION_TONES } from './pillTones'
import type { TabProps } from './types'
import { WithdrawButton } from './WithdrawDialog'

const STATUS_ORDER: Record<string, number> = { active: 0, joined: 1, withdrawn: 2, removed: 3 }

/** Participants (§3.2): names and participation status only. */
export function ParticipantsTab({ view }: TabProps) {
  const participants = useParticipants(view.id)
  const remove = useRemoveParticipant(view.id)
  const toast = useToast()
  const [removing, setRemoving] = useState<Participant | null>(null)
  const canManage = view.viewer.can.manageParticipants

  const list = [...(participants.data ?? [])].sort(
    (a, b) =>
      Number(b.isMe) - Number(a.isMe) ||
      Number(b.isOrganizer) - Number(a.isOrganizer) ||
      (STATUS_ORDER[a.status] ?? 9) - (STATUS_ORDER[b.status] ?? 9) ||
      a.displayName.localeCompare(b.displayName),
  )

  return (
    <section className="flex flex-col gap-gutter-md">
      <div className="flex flex-wrap items-center justify-between gap-gutter-md">
        <div>
          <h2 className="font-headline text-headline-md text-light-on-primary">
            Participants{participants.data ? ` (${participants.data.length})` : ''}
          </h2>
          <p className="font-body text-body-md text-light-on-primary-container">
            Display names and participation status only. Restrictions and assignments are strictly private.
          </p>
        </div>
        <WithdrawButton view={view} />
      </div>

      {participants.isPending ? (
        <Skeleton className="h-48 rounded-md bg-light-surface-container-lowest/70" />
      ) : participants.isError ? (
        <Alert variant="error">{friendlyMessage(participants.error)}</Alert>
      ) : (
        <div className="overflow-x-auto rounded-md border border-light-outline-variant bg-light-surface-container-lowest">
          <table className="w-full border-collapse text-left">
            <thead className="border-b border-light-outline-variant bg-light-surface-container-low">
              <tr>
                <th scope="col" className="px-gutter-lg py-gutter-sm font-label text-label-sm text-light-on-surface-variant">
                  PARTICIPANT
                </th>
                <th scope="col" className="px-gutter-lg py-gutter-sm font-label text-label-sm text-light-on-surface-variant">
                  STATUS
                </th>
                <th
                  scope="col"
                  className="px-gutter-lg py-gutter-sm text-right font-label text-label-sm text-light-on-surface-variant"
                >
                  {canManage ? 'ORGANIZER ACTION' : <span className="sr-only">Notes</span>}
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-light-outline-variant">
              {list.map((p) => {
                const gone = p.status === 'withdrawn' || p.status === 'removed'
                const removable = canManage && !p.isMe && (p.status === 'joined' || p.status === 'active')
                return (
                  <tr key={p.participantId}>
                    <td
                      className={cn(
                        'px-gutter-lg py-gutter-md font-title text-title-md',
                        gone ? 'text-light-on-surface-variant' : 'text-light-on-surface',
                      )}
                    >
                      <span className="break-words">{p.displayName}</span>
                      {p.isMe ? <span className="font-body text-body-md"> (You)</span> : null}
                    </td>
                    <td className="px-gutter-lg py-gutter-md">
                      <Pill tone={PARTICIPATION_TONES[p.status] ?? 'neutral'}>{p.status}</Pill>
                    </td>
                    <td className="px-gutter-lg py-gutter-md text-right font-body text-body-md text-light-on-surface-variant">
                      {removable ? (
                        <button
                          type="button"
                          onClick={() => setRemoving(p)}
                          className="font-label text-label-sm text-light-error hover:underline"
                          aria-label={`Remove ${p.displayName}`}
                        >
                          Remove
                        </button>
                      ) : p.isOrganizer ? (
                        'Organizer'
                      ) : (
                        '—'
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      <ConfirmDialog
        open={removing !== null}
        danger
        title={`Remove ${removing?.displayName ?? ''}?`}
        confirmLabel="Remove"
        busy={remove.isPending}
        onCancel={() => setRemoving(null)}
        onConfirm={() => {
          if (!removing) return
          remove.mutate(removing.participantId, {
            onSuccess: () => {
              toast.show(`${removing.displayName} was removed.`, 'success')
              setRemoving(null)
            },
            onError: (error) => {
              toast.show(friendlyMessage(error), 'error')
              setRemoving(null)
            },
          })
        }}
      >
        <p>They leave the exchange and can't rejoin with the invite link.</p>
      </ConfirmDialog>
    </section>
  )
}
