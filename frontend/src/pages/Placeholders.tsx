import { useState } from 'react'
import { Link, useLocation, useParams } from 'react-router'
import { friendlyMessage } from '../api/errors'
import { useExchange } from '../api/exchanges'
import { Alert } from '../components/ui/Alert'
import { StatusBadge } from '../components/ui/Badges'
import { Button } from '../components/ui/Button'
import { EmptyState, Skeleton } from '../components/ui/Feedback'
import { Icon } from '../components/ui/Icon'
import { useToast } from '../components/ui/toast'
import { useViewerTimeZone } from '../features/viewerTimeZone'
import { formatDateTime } from '../lib/format'
import type { CreatedState } from './CreateExchangePage'

/*
 * Temporary workspace. Phase 8.3 replaces it with the full exchange workspace (sample 5). For now it
 * shows the exchange's name and status and, for the organizer, the invite link to share.
 */
export function WorkspacePage() {
  const { id = '' } = useParams()
  const location = useLocation()
  const created = (location.state as Partial<CreatedState> | null)?.created
  const exchange = useExchange(id)
  const timeZone = useViewerTimeZone()

  return (
    <>
      <Link
        to="/"
        className="inline-flex items-center gap-1 self-start font-label text-label-lg text-gold-container hover:underline"
      >
        <Icon name="arrow_back" className="text-[18px]" />
        <span>Back to My Exchanges</span>
      </Link>

      {created ? (
        <Alert variant="success">
          Exchange created. Share the invite link below with your group.
          {created.warnings.length ? (
            <ul className="mt-gutter-xs list-disc pl-gutter-md">
              {created.warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          ) : null}
        </Alert>
      ) : null}

      {exchange.isPending ? (
        <Skeleton className="h-40 rounded-xl bg-light-surface-container-lowest/70" />
      ) : exchange.isError ? (
        <Alert variant="error">{friendlyMessage(exchange.error)}</Alert>
      ) : (
        <>
          <header className="flex flex-col gap-gutter-sm">
            <div className="flex flex-wrap items-center gap-gutter-sm">
              <StatusBadge status={exchange.data.status} />
              {exchange.data.organizerName ? (
                <span className="font-body text-body-md text-light-on-primary-container">
                  Organized by <strong className="text-light-on-primary">{exchange.data.organizerName}</strong>
                </span>
              ) : null}
            </div>
            <h1 className="break-words font-headline text-display-lg-mobile text-light-on-primary lg:text-display-lg">
              {exchange.data.name}
            </h1>
            <p className="font-body text-body-md text-light-on-primary-container">
              Registration closes {formatDateTime(exchange.data.deadlines.registration, timeZone)} · Gift exchange{' '}
              {formatDateTime(exchange.data.deadlines.exchangeAt, timeZone)}
            </p>
          </header>
          {exchange.data.inviteUrl ? <InviteLinkCard url={exchange.data.inviteUrl} highlight={Boolean(created)} /> : null}
          <EmptyState icon="card_giftcard" title="The exchange workspace is coming next">
            Wishlists, restrictions, participants and the draw will be managed here.
          </EmptyState>
        </>
      )}
    </>
  )
}

function InviteLinkCard({ url, highlight }: { url: string; highlight: boolean }) {
  const toast = useToast()
  const [copied, setCopied] = useState(false)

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
      className={`flex flex-col gap-gutter-sm rounded-md border-2 bg-light-surface-container-lowest p-gutter-lg shadow-sm ${
        highlight ? 'border-gold ring-4 ring-gold/40' : 'border-light-outline-variant'
      }`}
    >
      <h2 id="invite-title" className="font-headline text-headline-md text-light-on-surface">
        Invite link
      </h2>
      <p className="font-body text-body-md text-light-on-surface-variant">
        Anyone with this link can join until registration closes.
      </p>
      <div className="flex flex-col gap-gutter-sm sm:flex-row">
        <input
          readOnly
          value={url}
          aria-label="Invite link"
          onFocus={(e) => e.currentTarget.select()}
          className="w-full rounded border border-light-outline-variant bg-light-surface-container-low px-gutter-md py-gutter-sm font-mono text-mono-md text-light-on-surface"
        />
        <Button variant="secondary" icon={copied ? 'check' : 'content_copy'} onClick={() => void copy()}>
          {copied ? 'Copied' : 'Copy link'}
        </Button>
      </div>
    </section>
  )
}
