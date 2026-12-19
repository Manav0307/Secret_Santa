import { useState, type ReactNode } from 'react'
import { friendlyMessage } from '../../api/errors'
import type { Proposal } from '../../api/types'
import { useMyProposals, useResolutionSummary, useRespondToProposal } from '../../api/workspace'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { ConfirmDialog } from '../../components/ui/ConfirmDialog'
import { EmptyState, Skeleton } from '../../components/ui/Feedback'
import { useToast } from '../../components/ui/toast'
import { approvalsLine, proposalRound, proposedChange } from '../../features/workspace/resolution'
import { isCountedParticipant } from '../../features/workspace/tabs'
import { formatDateTime } from '../../lib/format'
import { Countdown } from './Countdown'
import { Pill } from './Pill'
import { RISK_TONES } from './pillTones'
import type { TabProps } from './types'

/**
 * Resolution (§3.7). Participants see only their own consent requests; the organizer sees read-only
 * aggregates with no names. An organizer who also participates sees both, stacked.
 */
export function ResolutionTab({ view, timeZone }: TabProps) {
  const participant = isCountedParticipant(view)
  const organizer = view.viewer.isOrganizer
  return (
    <section className="flex flex-col gap-gutter-lg">
      <div>
        <h2 className="font-headline text-headline-md text-light-on-primary">Automated Restriction Resolution</h2>
        <p className="font-body text-body-md text-light-on-primary-container">
          Strict privacy: participants see only their own proposal; organizers see read-only aggregates.
        </p>
      </div>
      {participant ? <MyRequests exchangeId={view.id} /> : null}
      {organizer ? <OrganizerSummary exchangeId={view.id} timeZone={timeZone} /> : null}
    </section>
  )
}

// ---------------------------------------------------------------- participant: my consent requests
function MyRequests({ exchangeId }: { exchangeId: string }) {
  const proposals = useMyProposals(exchangeId, true)
  if (proposals.isPending) return <Skeleton className="h-56 max-w-2xl rounded-md bg-light-surface-container-lowest/70" />
  if (proposals.isError) return <Alert variant="error">{friendlyMessage(proposals.error)}</Alert>
  if (proposals.data.length === 0) {
    return (
      <EmptyState icon="mark_email_read" title="No requests for you" className="max-w-2xl">
        None of your restrictions need a decision right now. If a change is needed from you, it appears here and you
        get a notification.
      </EmptyState>
    )
  }
  return (
    <div className="flex max-w-2xl flex-col gap-gutter-md" data-testid="my-proposals">
      {proposals.data.map((p) => (
        <ConsentCard key={p.proposalId} exchangeId={exchangeId} proposal={p} />
      ))}
    </div>
  )
}

function ConsentCard({ exchangeId, proposal }: { exchangeId: string; proposal: Proposal }) {
  const respond = useRespondToProposal(exchangeId)
  const toast = useToast()
  const [decision, setDecision] = useState<'ACCEPT' | 'DECLINE' | null>(null)
  const round = proposalRound(proposal.proposalId)
  const name = proposal.restriction.otherDisplayName ?? 'this person'
  const expired = new Date(proposal.expiresAt) <= new Date()

  return (
    <article className="flex flex-col gap-gutter-md rounded-md border border-gold/50 bg-light-surface-container-lowest p-gutter-lg shadow-sm">
      <header className="flex flex-wrap items-start justify-between gap-gutter-sm">
        <div>
          <span className="font-label text-label-sm text-warning">
            PRIVATE CONSENT REQUEST{round ? ` · ROUND ${round}` : ''}
          </span>
          <h3 className="font-headline text-headline-md text-light-on-surface">
            Relax your restriction against {name}?
          </h3>
        </div>
        <Countdown to={proposal.expiresAt} />
      </header>
      <p className="font-body text-body-md text-light-on-surface">{proposal.message}</p>
      <div className="rounded border border-light-outline-variant bg-light-surface-container-low p-gutter-md">
        <span className="font-label text-label-sm text-light-on-surface-variant">PROPOSED CHANGE (YOUR RESTRICTION ONLY)</span>
        <p className="mt-0.5 font-title text-title-md text-light-on-surface">
          {proposedChange(proposal.restriction.direction)} <strong>{name}</strong>
          {proposal.restriction.direction ? ` (${proposal.restriction.direction})` : ''}
        </p>
      </div>
      <p className="font-body text-body-md text-light-on-surface-variant">
        Declining locks this restriction for the rest of this resolution cycle so you will not be asked again. Note: if
        accepted, the final draw is randomized across all valid matchings.
      </p>
      {respond.isError ? <Alert variant="error">{friendlyMessage(respond.error)}</Alert> : null}
      <footer className="flex flex-wrap items-center gap-gutter-sm border-t border-light-outline-variant pt-gutter-sm">
        <Button disabled={expired} onClick={() => setDecision('ACCEPT')}>
          Accept Proposed Change
        </Button>
        <Button variant="outline" disabled={expired} onClick={() => setDecision('DECLINE')}>
          Decline &amp; Lock Restriction
        </Button>
      </footer>
      <ConfirmDialog
        open={decision !== null}
        title={decision === 'ACCEPT' ? 'Accept this change?' : 'Decline this change?'}
        confirmLabel={decision === 'ACCEPT' ? 'Yes, accept' : 'Yes, decline'}
        busy={respond.isPending}
        onCancel={() => setDecision(null)}
        onConfirm={() => {
          if (!decision) return
          respond.mutate(
            { proposalId: proposal.proposalId, decision },
            {
              onSuccess: () => {
                toast.show(
                  decision === 'ACCEPT'
                    ? 'Thanks. Your answer was recorded.'
                    : 'Declined. Your restriction stays in place.',
                  'success',
                )
                setDecision(null)
              },
              onError: () => setDecision(null),
            },
          )
        }}
      >
        <p>
          {decision === 'ACCEPT'
            ? `Your restriction against ${name} is relaxed if everyone asked in this round agrees. You can't change your answer afterwards.`
            : `Your restriction against ${name} stays, and you won't be asked about it again in this cycle. You can't change your answer afterwards.`}
        </p>
      </ConfirmDialog>
    </article>
  )
}

// ---------------------------------------------------------------- organizer: aggregate summary
function OrganizerSummary({ exchangeId, timeZone }: { exchangeId: string; timeZone: string }) {
  const summary = useResolutionSummary(exchangeId, true)
  if (summary.isPending) return <Skeleton className="h-64 max-w-3xl rounded-md bg-light-surface-container-lowest/70" />
  if (summary.isError) return <Alert variant="error">{friendlyMessage(summary.error)}</Alert>
  const s = summary.data
  const dash = (n: number | null) => (n === null ? '—' : String(n))

  return (
    <article
      data-testid="resolution-summary"
      className="flex max-w-3xl flex-col gap-gutter-lg rounded-md border border-light-outline-variant bg-light-surface-container-lowest p-gutter-lg shadow-sm"
    >
      <header className="flex flex-wrap items-center justify-between gap-gutter-sm border-b border-light-outline-variant pb-gutter-md">
        <div>
          <span className="font-label text-label-sm text-light-on-surface-variant">ORGANIZER READ-ONLY SUMMARY</span>
          <h3 className="font-headline text-headline-md text-light-on-surface">
            {s.cycle ? `Cycle ${s.cycle}` : 'Resolution'}
            {s.round ? ` · Resolution Round ${s.round}` : ''}
          </h3>
        </div>
        <Pill tone={RISK_TONES[s.dismissalRisk] ?? 'warning'}>Dismissal Risk: {s.dismissalRisk}</Pill>
      </header>

      <dl className="grid grid-cols-2 gap-gutter-md tabular-nums sm:grid-cols-3">
        <Stat label="OPTIMAL SOLUTIONS" big>
          {s.optimalSolutionsFound === null ? '—' : `${s.optimalSolutionsFound} found`}
        </Stat>
        <Stat label="MIN CHANGES REQUIRED" big>
          {dash(s.minimumChangesRequired)}
        </Stat>
        <Stat label="PARTICIPANTS AFFECTED" big>
          {dash(s.participantsAffected)}
        </Stat>
        <Stat label="APPROVAL PROGRESS">{approvalsLine(s.approvals)}</Stat>
        <Stat label="ROUND EXPIRES">
          {s.roundExpiresAt ? (
            <span className="flex flex-col items-start gap-1">
              <span>{formatDateTime(s.roundExpiresAt, timeZone)}</span>
              {s.roundStatus === 'awaiting_consent' ? <Countdown to={s.roundExpiresAt} /> : null}
            </span>
          ) : (
            '—'
          )}
        </Stat>
        <Stat label="PLANNING DEADLINE">{formatDateTime(s.planningDeadline, timeZone)}</Stat>
      </dl>
      {s.rejectedRoundsThisCycle > 0 ? (
        <p className="font-body text-body-md text-light-on-surface-variant">
          {s.rejectedRoundsThisCycle} {s.rejectedRoundsThisCycle === 1 ? 'round was' : 'rounds were'} declined in this
          cycle.
        </p>
      ) : null}

      <p className="border-t border-light-outline-variant pt-gutter-md font-body text-body-md text-light-on-surface-variant">
        Aggregate status only. Organizers cannot select candidate solutions, override participant declines, or view
        individual restrictions.
      </p>
    </article>
  )
}

function Stat({ label, children, big = false }: { label: string; children: ReactNode; big?: boolean }) {
  return (
    <div className="rounded bg-light-surface-container-low p-gutter-md">
      <dt className="font-label text-label-sm text-light-on-surface-variant">{label}</dt>
      <dd
        className={
          big ? 'font-headline text-headline-lg text-light-on-surface' : 'mt-1 font-title text-title-md text-light-on-surface'
        }
      >
        {children}
      </dd>
    </div>
  )
}
