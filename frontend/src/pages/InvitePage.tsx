import { useState, type ReactNode } from 'react'
import { Link, useParams } from 'react-router'
import { friendlyMessage, isApiError } from '../api/errors'
import { useConfirm, useInvite, useJoin } from '../api/invites'
import { useMe } from '../api/me'
import type { CannotJoinReason, InvitePreview } from '../api/types'
import { FullPage } from '../components/layout/FullPage'
import { Alert } from '../components/ui/Alert'
import { Button } from '../components/ui/Button'
import { Skeleton } from '../components/ui/Feedback'
import { Icon } from '../components/ui/Icon'
import { buttonClasses } from '../components/ui/styles'
import { useViewerTimeZone } from '../features/viewerTimeZone'
import { formatBudget, formatDateTime } from '../lib/format'

function cannotJoinText(reason: Exclude<CannotJoinReason, 'ALREADY_MEMBER'>, participatingMax?: number): string {
  switch (reason) {
    case 'REMOVED_BY_ORGANIZER':
      return 'The organizer removed you from this exchange, so you can’t join it again.'
    case 'EXCHANGE_FULL':
      return 'This exchange is full. Ask the organizer whether they can make room.'
    case 'USER_LIMIT_REACHED':
      return `You’ve reached the limit of ${participatingMax ?? 'your'} active exchanges you can take part in. Leave or finish one to join this one.`
  }
}

type Step = 'join' | 'confirm' | 'active'

/** Invite preview, join and confirm (sample 4; design §3.3). The sample's state toggle is gone. */
export function InvitePage() {
  const { code = '' } = useParams()
  const invite = useInvite(code)

  return (
    <FullPage brandTo="/">
      {invite.isPending ? (
        <LoadingCard />
      ) : invite.isError ? (
        isApiError(invite.error, 'INVITE_EXPIRED') || isApiError(invite.error, 'NOT_FOUND') ? (
          <ExpiredCard />
        ) : (
          <main className="flex w-full max-w-xl flex-col gap-gutter-md rounded-xl border-2 border-gold/60 bg-light-surface-container-lowest p-gutter-xl shadow-md">
            <Alert variant="error">{friendlyMessage(invite.error)}</Alert>
            <Button variant="outline" onClick={() => void invite.refetch()}>
              Try again
            </Button>
          </main>
        )
      ) : (
        <InviteCard code={code} preview={invite.data} onStale={() => void invite.refetch()} />
      )}
    </FullPage>
  )
}

function LoadingCard() {
  return (
    <main aria-busy="true" aria-label="Loading invitation" className="flex w-full max-w-xl flex-col gap-gutter-md rounded-xl border-2 border-gold/60 bg-light-surface-container-lowest p-gutter-xl shadow-md">
      <Skeleton className="h-8 w-2/3" />
      <Skeleton className="h-4 w-1/2" />
      <Skeleton className="h-28" />
      <Skeleton className="h-11" />
    </main>
  )
}

function ExpiredCard() {
  return (
    <main className="flex w-full max-w-xl flex-col items-center gap-gutter-md rounded-xl border-2 border-gold/60 bg-light-surface-container-lowest p-gutter-xl text-center shadow-md">
      <span className="flex h-14 w-14 items-center justify-center rounded-full bg-light-error-container text-light-on-error-container">
        <Icon name="link_off" className="text-[28px]" />
      </span>
      <span className="rounded-full bg-light-error-container px-gutter-sm py-0.5 font-label text-label-sm text-light-on-error-container">
        INVITE EXPIRED OR ROTATED
      </span>
      <h1 className="font-headline text-headline-lg text-light-on-surface">This invitation link is no longer valid</h1>
      <p className="max-w-md font-body text-body-lg text-light-on-surface-variant">
        The organizer may have rotated the invite link, or the registration deadline has already passed. Ask the
        organizer for a fresh link.
      </p>
      <Link to="/" className={`${buttonClasses('outline')} mt-gutter-xs`}>
        Return to My Exchanges
      </Link>
    </main>
  )
}

function Detail({ label, children, mono = false }: { label: string; children: ReactNode; mono?: boolean }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="font-label text-label-sm text-light-on-surface-variant">{label}</dt>
      <dd className={mono ? 'font-mono text-title-md tabular-nums text-light-on-surface' : 'font-body text-body-md font-bold text-light-on-surface'}>
        {children}
      </dd>
    </div>
  )
}

function initialStep(preview: InvitePreview): Step {
  if (preview.participationStatus === 'active') return 'active'
  if (preview.participationStatus === 'joined') return 'confirm'
  return 'join'
}

function InviteCard({ code, preview, onStale }: { code: string; preview: InvitePreview; onStale: () => void }) {
  const timeZone = useViewerTimeZone()
  const me = useMe()
  const [progress, setProgress] = useState<Step | null>(null)
  const [expired, setExpired] = useState(false)
  const join = useJoin(code)
  const confirm = useConfirm()
  const step = progress ?? initialStep(preview)
  const closes = formatDateTime(preview.deadlines.registration, timeZone, { year: true })

  if (expired) return <ExpiredCard />

  const blocked =
    step === 'join' && preview.cannotJoinReason && preview.cannotJoinReason !== 'ALREADY_MEMBER'
      ? preview.cannotJoinReason
      : null

  function doJoin() {
    join.mutate(undefined, {
      onSuccess: (res) => setProgress(res.status === 'active' ? 'active' : 'confirm'),
      onError: (err) => {
        if (isApiError(err, 'INVITE_EXPIRED')) setExpired(true)
        else if (isApiError(err, 'ALREADY_MEMBER')) onStale()
      },
    })
  }

  function doConfirm() {
    confirm.mutate(preview.exchangeId, { onSuccess: () => setProgress('active') })
  }

  return (
    <main className="relative w-full max-w-xl overflow-hidden rounded-xl border-2 border-gold/60 bg-light-surface-container-lowest shadow-md">
      <div className="relative flex flex-col gap-gutter-sm overflow-hidden border-b-2 border-gold/50 bg-gradient-to-br from-light-primary to-light-primary-container p-gutter-xl text-light-on-primary">
        <Icon name="ac_unit" className="pointer-events-none absolute -bottom-6 -right-4 select-none text-[120px] text-white/10" />
        <div className="relative z-10 flex flex-wrap items-center justify-between gap-gutter-sm">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-gold/50 bg-light-secondary px-gutter-sm py-0.5 font-label text-label-sm text-light-on-secondary">
            <Icon name="mail" className="text-[14px]" />
            <span>CHRISTMAS INVITATION</span>
          </span>
          <span className="max-w-full truncate font-mono text-label-sm text-light-on-primary-container">/join/{code}</span>
        </div>
        <h1 className="relative z-10 text-balance break-words font-headline text-display-lg-mobile text-light-on-primary lg:text-headline-lg">
          {preview.name}
        </h1>
        {preview.organizerName ? (
          <p className="relative z-10 font-body text-body-md text-light-on-primary-container">
            Invited by <strong className="text-light-on-primary">{preview.organizerName}</strong> · Organizer
          </p>
        ) : null}
      </div>

      <div className="flex flex-col gap-gutter-lg p-gutter-xl">
        <p className="whitespace-pre-line font-body text-body-lg text-light-on-surface">
          {preview.description ||
            'Join to add your wishlist and set any gifting restrictions before registration closes.'}
        </p>

        <dl className="grid grid-cols-1 gap-gutter-md rounded-md border border-light-outline-variant bg-light-surface-container-low p-gutter-md sm:grid-cols-2">
          <Detail label="GIFT BUDGET" mono>
            {formatBudget(preview.budget, ' – ')}
          </Detail>
          <Detail label="PARTICIPANTS">
            <span className="font-title text-title-md tabular-nums">
              {preview.participantCount} joined / {preview.maxParticipants} max
            </span>
          </Detail>
          <Detail label="REGISTRATION CLOSES">{closes}</Detail>
          <Detail label="GIFT EXCHANGE DATE">{formatDateTime(preview.deadlines.exchangeAt, timeZone, { year: true })}</Detail>
        </dl>

        {blocked ? (
          <div className="flex flex-col gap-gutter-md">
            <Alert variant="warning">{cannotJoinText(blocked, me.data?.limits.participatingMax)}</Alert>
            <Link to="/" className={buttonClasses('outline')}>
              Return to My Exchanges
            </Link>
          </div>
        ) : step === 'join' ? (
          <div className="flex flex-col gap-gutter-sm">
            {join.isError && !isApiError(join.error, 'INVITE_EXPIRED') ? (
              <Alert variant="error">{friendlyMessage(join.error)}</Alert>
            ) : null}
            <Button variant="secondary" icon="person_add" fullWidth onClick={doJoin} loading={join.isPending}>
              Join Exchange
            </Button>
            <p className="text-center font-body text-body-md text-light-on-surface-variant">
              Joining reserves your spot. You will confirm participation in the next step.
            </p>
          </div>
        ) : step === 'confirm' ? (
          <div className="flex flex-col gap-gutter-md rounded-md border border-gold/40 bg-gold-container/50 p-gutter-md">
            <div className="flex items-start gap-gutter-sm">
              <Icon name="how_to_reg" className="mt-0.5 shrink-0 text-[20px] text-on-gold-container" />
              <div>
                <p className="font-title text-title-md text-light-on-surface">Status: Joined (Confirmation required)</p>
                <p className="font-body text-body-md text-light-on-surface-variant">
                  Confirm participation before {closes} so you are included in the Secret Santa draw.
                </p>
              </div>
            </div>
            {confirm.isError ? <Alert variant="error">{friendlyMessage(confirm.error)}</Alert> : null}
            <Button icon="check_circle" fullWidth onClick={doConfirm} loading={confirm.isPending}>
              Confirm Participation
            </Button>
          </div>
        ) : (
          <div className="flex flex-col gap-gutter-md rounded-md border border-success/30 bg-success-container p-gutter-md text-on-success-container">
            <div className="flex items-start gap-gutter-sm">
              <Icon name="verified" className="mt-0.5 shrink-0 text-[20px]" />
              <div>
                <p className="font-title text-title-md">You&apos;re active in this exchange!</p>
                <p className="font-body text-body-md">
                  Head to the Exchange Workspace to add your wishlist and any gifting restrictions.
                </p>
              </div>
            </div>
            <Link to={`/exchanges/${preview.exchangeId}`} className={buttonClasses('primary')}>
              <span>Open Exchange Workspace</span>
              <Icon name="arrow_forward" className="text-[18px]" />
            </Link>
          </div>
        )}
      </div>
    </main>
  )
}
