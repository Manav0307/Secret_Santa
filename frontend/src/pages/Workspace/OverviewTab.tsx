import { useState } from 'react'
import { friendlyMessage } from '../../api/errors'
import { useConfirm } from '../../api/invites'
import type { ExchangeView } from '../../api/types'
import { useComplete, useFinalize, useRotateInvite, useStartDraw } from '../../api/workspace'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { Card, CardTitle } from '../../components/ui/Card'
import { ConfirmDialog } from '../../components/ui/ConfirmDialog'
import { useToast } from '../../components/ui/toast'
import { lifecycleSteps, type StepState } from '../../features/workspace/lifecycle'
import { formatDateTime } from '../../lib/format'
import { cn } from '../../lib/cn'
import { CancelDialog } from './CancelDialog'
import { EditExchangeModal } from './EditExchangeModal'
import { Pill } from './Pill'
import type { TabProps } from './types'
import { WithdrawButton } from './WithdrawDialog'

export function OverviewTab({ view, timeZone, highlightInvite }: TabProps & { highlightInvite: boolean }) {
  const organizer = view.viewer.isOrganizer
  const participant = view.viewer.participantId !== null
  return (
    <div className="grid grid-cols-1 items-start gap-gutter-lg lg:grid-cols-12">
      <div className="flex flex-col gap-gutter-lg lg:col-span-8">
        <Lifecycle view={view} timeZone={timeZone} />
        {view.inviteUrl ? <InviteCard view={view} highlight={highlightInvite} /> : null}
        {participant ? <YourParticipation view={view} /> : null}
      </div>
      <aside className="flex flex-col gap-gutter-lg lg:col-span-4">
        <ParticipationSummary view={view} />
        {organizer ? <OrganizerControls view={view} timeZone={timeZone} /> : null}
      </aside>
    </div>
  )
}

// ---------------------------------------------------------------- lifecycle stepper
const STEP_STYLES: Record<StepState, { box: string; label: string }> = {
  done: { box: 'bg-success-container/60 border-success/30', label: 'text-on-success-container' },
  now: { box: 'bg-gold-container border-gold/50', label: 'text-on-gold-container' },
  upcoming: {
    box: 'bg-light-surface-container-low border-light-outline-variant',
    label: 'text-light-on-surface-variant',
  },
  stopped: {
    box: 'bg-light-surface-container-low border-light-outline-variant opacity-70',
    label: 'text-light-on-surface-variant',
  },
}

function Lifecycle({ view, timeZone }: { view: ExchangeView; timeZone: string }) {
  const steps = lifecycleSteps(view, timeZone)
  return (
    <Card>
      <CardTitle>Exchange Lifecycle</CardTitle>
      <ol className="grid grid-cols-1 gap-gutter-md sm:grid-cols-4">
        {steps.map((step) => (
          <li
            key={step.key}
            aria-current={step.state === 'now' ? 'step' : undefined}
            data-state={step.state}
            className={cn('flex flex-col gap-0.5 rounded border p-gutter-sm', STEP_STYLES[step.state].box)}
          >
            <span className={cn('font-label text-label-sm uppercase', STEP_STYLES[step.state].label)}>
              {step.label}
              {step.state === 'now' ? ' (now)' : ''}
            </span>
            <span className="font-title text-title-md text-light-on-surface">{step.title}</span>
            <span className="font-body text-body-md text-light-on-surface-variant">{step.detail}</span>
          </li>
        ))}
      </ol>
    </Card>
  )
}

// ---------------------------------------------------------------- invite card (organizer, registration)
function InviteCard({ view, highlight }: { view: ExchangeView; highlight: boolean }) {
  const toast = useToast()
  const rotate = useRotateInvite(view.id)
  const [copied, setCopied] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const url = view.inviteUrl ?? ''

  async function copy() {
    try {
      await navigator.clipboard.writeText(url)
      setCopied(true)
      toast.show('Invite link copied.', 'success')
    } catch {
      toast.show('Copy failed. Select the link and copy it manually.', 'error')
    }
  }

  return (
    <section
      aria-labelledby="invite-title"
      data-testid="invite-card"
      className={cn(
        'flex flex-col gap-gutter-md rounded-md border bg-light-surface-container-lowest p-gutter-lg',
        highlight ? 'border-2 border-gold ring-4 ring-gold/40' : 'border-light-outline-variant',
      )}
    >
      <div className="flex flex-wrap items-start justify-between gap-gutter-md">
        <div>
          <h2 id="invite-title" className="font-headline text-headline-md text-light-on-surface">
            Private Invite Link
          </h2>
          <p className="text-balance font-body text-body-md text-light-on-surface-variant">
            Active during Registration only. Rotating invalidates the previous code.
          </p>
        </div>
        <Pill>Organizer Only</Pill>
      </div>
      <div className="flex flex-col items-stretch gap-gutter-sm sm:flex-row sm:items-center">
        <input
          readOnly
          value={url}
          aria-label="Invite link"
          onFocus={(e) => e.currentTarget.select()}
          className="min-w-0 flex-1 rounded border border-light-outline-variant bg-light-surface-container-low px-gutter-md py-gutter-sm font-mono text-mono-md text-light-on-surface"
        />
        <Button icon={copied ? 'check' : 'content_copy'} onClick={() => void copy()}>
          {copied ? 'Copied' : 'Copy Link'}
        </Button>
        {view.viewer.can.rotateInvite ? (
          <Button variant="outline" icon="autorenew" onClick={() => setConfirming(true)}>
            Rotate Code
          </Button>
        ) : null}
      </div>
      <ConfirmDialog
        open={confirming}
        title="Rotate the invite code?"
        confirmLabel="Rotate code"
        busy={rotate.isPending}
        onCancel={() => setConfirming(false)}
        onConfirm={() =>
          rotate.mutate(undefined, {
            onSuccess: () => {
              setConfirming(false)
              setCopied(false)
              toast.show('New invite link created. The old link no longer works.', 'success')
            },
            onError: (error) => {
              setConfirming(false)
              toast.show(friendlyMessage(error), 'error')
            },
          })
        }
      >
        <p>The current link stops working immediately. People who already joined stay in the exchange.</p>
      </ConfirmDialog>
    </section>
  )
}

// ---------------------------------------------------------------- counts
function ParticipationSummary({ view }: { view: ExchangeView }) {
  const pending = Math.max(0, view.counts.joined - view.counts.active)
  const tiles: [string, number, string][] = [
    ['Active', view.counts.active, 'text-light-primary'],
    ['Withdrawn', view.counts.withdrawn, 'text-light-on-surface'],
  ]
  return (
    <Card>
      <CardTitle>Participation Summary</CardTitle>
      <dl className="grid grid-cols-2 gap-gutter-md tabular-nums">
        {tiles.map(([label, value, tone]) => (
          <div key={label} className="rounded bg-light-surface-container-low p-gutter-md">
            <dt className="font-label text-label-sm uppercase text-light-on-surface-variant">{label}</dt>
            <dd className={cn('font-headline text-headline-lg', tone)}>{value}</dd>
          </div>
        ))}
      </dl>
      {view.status === 'REGISTRATION' ? (
        <p className="font-body text-body-md text-light-on-surface-variant">
          {pending > 0
            ? `${pending} ${pending === 1 ? 'person has' : 'people have'} joined but not confirmed yet.`
            : 'Everyone who joined has confirmed.'}
          {view.maxParticipants ? ` ${view.counts.joined} of ${view.maxParticipants} spots taken.` : ''}
        </p>
      ) : null}
    </Card>
  )
}

// ---------------------------------------------------------------- participant actions
const PARTICIPATION_TEXT: Record<string, string> = {
  joined: "You've reserved a spot. Confirm your participation so you're included in the draw.",
  active: "You're confirmed and included in the draw.",
  withdrawn: 'You withdrew from this exchange.',
  removed: 'The organizer removed you from this exchange.',
}

function YourParticipation({ view }: { view: ExchangeView }) {
  const confirm = useConfirm()
  const toast = useToast()
  const status = view.viewer.participationStatus ?? 'joined'
  const can = view.viewer.can
  const rejoin = status === 'withdrawn' && can.join

  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
        <CardTitle>Your Participation</CardTitle>
        <Pill tone={status === 'active' ? 'success' : status === 'joined' ? 'gold' : 'muted'}>{status}</Pill>
      </div>
      <p className="font-body text-body-md text-light-on-surface-variant">
        {PARTICIPATION_TEXT[status]}
        {rejoin ? ' Registration is still open: open the invite link again to rejoin.' : ''}
      </p>
      {confirm.isError ? <Alert variant="error">{friendlyMessage(confirm.error)}</Alert> : null}
      {can.confirm || can.withdraw ? (
        <div className="flex flex-wrap gap-gutter-sm">
          {can.confirm ? (
            <Button
              icon="how_to_reg"
              loading={confirm.isPending}
              onClick={() =>
                confirm.mutate(view.id, {
                  onSuccess: () => toast.show("You're confirmed. You'll be included in the draw.", 'success'),
                })
              }
            >
              Confirm participation
            </Button>
          ) : null}
          <WithdrawButton view={view} />
        </div>
      ) : null}
    </Card>
  )
}

// ---------------------------------------------------------------- organizer controls
function OrganizerControls({ view, timeZone }: { view: ExchangeView; timeZone: string }) {
  const can = view.viewer.can
  const toast = useToast()
  const startDraw = useStartDraw(view.id)
  const finalize = useFinalize(view.id)
  const complete = useComplete(view.id)
  const [dialog, setDialog] = useState<'finalize' | 'complete' | 'edit' | 'cancel' | null>(null)
  const [finalizeError, setFinalizeError] = useState<string | null>(null)
  const ended = ['COMPLETED', 'CANCELLED', 'DISMISSED'].includes(view.status)

  if (ended) {
    return (
      <Card>
        <CardTitle>Organizer Controls</CardTitle>
        <p className="font-body text-body-md text-light-on-surface-variant">
          This exchange has ended. There is nothing left to manage.
        </p>
      </Card>
    )
  }

  const drawRunning = view.status === 'PLANNING' && Boolean(view.draw?.requested)
  const close = () => setDialog(null)

  return (
    <Card className="gap-gutter-sm">
      <CardTitle>Organizer Controls</CardTitle>
      <p className="mb-gutter-xs font-body text-body-md text-light-on-surface-variant">
        Finalizing locks assignments and closes withdrawals for everyone.
      </p>
      {finalizeError ? (
        <Alert variant="error">
          <span data-testid="finalize-error">{finalizeError}</span>
        </Alert>
      ) : null}
      {startDraw.isError ? <Alert variant="error">{friendlyMessage(startDraw.error)}</Alert> : null}

      {view.status === 'PLANNING' ? (
        <Button
          fullWidth
          icon="casino"
          disabled={!can.startDraw}
          loading={startDraw.isPending}
          onClick={() =>
            startDraw.mutate(undefined, {
              onSuccess: () => toast.show('The draw has started. This page updates when it is ready.', 'success'),
            })
          }
        >
          {drawRunning ? 'Draw running…' : 'Start Draw'}
        </Button>
      ) : null}
      {view.status === 'DRAW_READY' ? (
        <Button
          fullWidth
          icon="lock"
          disabled={!can.finalize}
          onClick={() => {
            setFinalizeError(null)
            setDialog('finalize')
          }}
        >
          {view.draw?.recalculating ? 'Finalize (draw updating…)' : 'Finalize Draw Now'}
        </Button>
      ) : null}
      {can.edit ? (
        <Button fullWidth variant="outline" icon="edit_calendar" onClick={() => setDialog('edit')}>
          Edit Schedule / Budget
        </Button>
      ) : null}
      {view.status === 'FINALIZED' ? (
        <Button fullWidth variant="outline" icon="task_alt" disabled={!can.complete} onClick={() => setDialog('complete')}>
          {can.complete
            ? 'Mark Completed'
            : `Mark Completed (after ${formatDateTime(view.deadlines.exchangeAt, timeZone, { zone: false }).split(',')[0]})`}
        </Button>
      ) : null}
      {can.cancel ? (
        <Button fullWidth variant="danger" icon="cancel" className="mt-gutter-xs" onClick={() => setDialog('cancel')}>
          Cancel Exchange
        </Button>
      ) : null}

      <ConfirmDialog
        open={dialog === 'finalize'}
        title="Finalize the draw?"
        confirmLabel="Finalize draw"
        busy={finalize.isPending}
        onCancel={close}
        onConfirm={() =>
          finalize.mutate(undefined, {
            onSuccess: (result) => {
              close()
              toast.show(result.warning ?? 'Assignments are now locked.', 'success')
            },
            onError: (error) => {
              close()
              setFinalizeError(friendlyMessage(error))
            },
          })
        }
      >
        <p>
          Assignments become final. Participants can no longer withdraw, and everyone may start buying gifts. This
          can't be undone.
        </p>
      </ConfirmDialog>
      <ConfirmDialog
        open={dialog === 'complete'}
        title="Mark the exchange completed?"
        confirmLabel="Mark completed"
        busy={complete.isPending}
        onCancel={close}
        onConfirm={() =>
          complete.mutate(undefined, {
            onSuccess: () => {
              close()
              toast.show('Exchange marked as completed.', 'success')
            },
            onError: (error) => {
              close()
              toast.show(friendlyMessage(error), 'error')
            },
          })
        }
      >
        <p>This closes the exchange for everyone. Wishlists, assignments and incidents become read-only.</p>
      </ConfirmDialog>
      {dialog === 'edit' ? <EditExchangeModal view={view} timeZone={timeZone} onClose={close} /> : null}
      {dialog === 'cancel' ? <CancelDialog view={view} onClose={close} /> : null}
    </Card>
  )
}
