import { Link, useLocation, useParams, useSearchParams } from 'react-router'
import { friendlyMessage, isApiError } from '../../api/errors'
import type { ExchangeView } from '../../api/types'
import { useWorkspaceExchange } from '../../api/workspace'
import { Alert } from '../../components/ui/Alert'
import { RoleBadge, StatusBadge } from '../../components/ui/Badges'
import { Button } from '../../components/ui/Button'
import { EmptyState, Skeleton } from '../../components/ui/Feedback'
import { Icon } from '../../components/ui/Icon'
import { buttonClasses } from '../../components/ui/styles'
import { Tabs } from '../../components/ui/Tabs'
import { useViewerTimeZone } from '../../features/viewerTimeZone'
import { resolveTab, statusBanner, visibleTabs, type TabId } from '../../features/workspace/tabs'
import { formatBudget, formatDateTime } from '../../lib/format'
import type { CreatedState } from '../CreateExchangePage'
import { AssignmentTab } from './AssignmentTab'
import { IncidentsTab } from './IncidentsTab'
import { OverviewTab } from './OverviewTab'
import { ParticipantsTab } from './ParticipantsTab'
import { ResolutionTab } from './ResolutionTab'
import { RestrictionsTab } from './RestrictionsTab'
import type { TabProps } from './types'
import { WishlistTab } from './WishlistTab'

/** `/exchanges/:id?tab=`: the exchange workspace (sample 5). `GET /exchanges/{id}` drives everything. */
export function WorkspacePage() {
  const { id = '' } = useParams()
  const location = useLocation()
  const created = (location.state as Partial<CreatedState> | null)?.created
  const exchange = useWorkspaceExchange(id)
  const viewerZone = useViewerTimeZone()
  const [params, setParams] = useSearchParams()

  if (exchange.isPending) return <WorkspaceSkeleton />

  if (exchange.isError) {
    const error = exchange.error
    if (isApiError(error, 'NOT_FOUND') || isApiError(error, 'FORBIDDEN') || isApiError(error, 'REMOVED_BY_ORGANIZER')) {
      return (
        <>
          <BackLink />
          <EmptyState
            icon="search_off"
            title="Exchange not found"
            action={
              <Link to="/" className={buttonClasses('primary')}>
                Go to My Exchanges
              </Link>
            }
          >
            {isApiError(error, 'REMOVED_BY_ORGANIZER')
              ? 'The organizer removed you from this exchange.'
              : "This exchange doesn't exist, or you're not a member of it. Ask the organizer for an invite link."}
          </EmptyState>
        </>
      )
    }
    return (
      <>
        <BackLink />
        <Alert variant="error">
          <p>{friendlyMessage(error)}</p>
          <Button variant="outline" size="sm" className="mt-gutter-sm" onClick={() => void exchange.refetch()}>
            Try again
          </Button>
        </Alert>
      </>
    )
  }

  const view = exchange.data
  const timeZone = view.timezone || viewerZone
  const tab = resolveTab(view, params.get('tab'))
  const openTab = (next: TabId) =>
    setParams(
      (prev) => {
        const out = new URLSearchParams(prev)
        if (next === 'overview') out.delete('tab')
        else out.set('tab', next)
        return out
      },
      { replace: true },
    )
  const props: TabProps = { view, timeZone, openTab }

  return (
    <>
      <WorkspaceHeader view={view} timeZone={timeZone} />
      {created ? (
        <Alert variant="success">
          Exchange created. Share the invite link with your group.
          {created.warnings?.length ? (
            <ul className="mt-gutter-xs list-disc pl-gutter-md">
              {created.warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          ) : null}
        </Alert>
      ) : null}
      <Tabs
        label="Exchange workspace sections"
        items={visibleTabs(view)}
        value={tab}
        onChange={(next) => openTab(next as TabId)}
      >
        <TabPanel tab={tab} props={props} highlightInvite={Boolean(created)} />
      </Tabs>
    </>
  )
}

function TabPanel({ tab, props, highlightInvite }: { tab: TabId; props: TabProps; highlightInvite: boolean }) {
  switch (tab) {
    case 'participants':
      return <ParticipantsTab {...props} />
    case 'wishlist':
      return <WishlistTab {...props} />
    case 'restrictions':
      return <RestrictionsTab {...props} />
    case 'assignment':
      return <AssignmentTab {...props} />
    case 'resolution':
      return <ResolutionTab {...props} />
    case 'incidents':
      return <IncidentsTab {...props} />
    default:
      return <OverviewTab {...props} highlightInvite={highlightInvite} />
  }
}

function BackLink() {
  return (
    <Link
      to="/"
      className="inline-flex items-center gap-1 self-start font-label text-label-lg text-gold-container hover:underline"
    >
      <Icon name="arrow_back" className="text-[18px]" />
      <span>My Exchanges</span>
    </Link>
  )
}

function WorkspaceHeader({ view, timeZone }: { view: ExchangeView; timeZone: string }) {
  const banner = statusBanner(view, timeZone)
  const organizer = view.viewer.isOrganizer
  return (
    <section className="flex flex-col gap-gutter-md">
      <div className="flex flex-col gap-gutter-xs">
        <div className="flex flex-wrap items-center gap-gutter-sm">
          <BackLink />
          <span aria-hidden="true" className="text-light-on-primary-container">
            /
          </span>
          <RoleBadge
            role={organizer ? 'organizer' : 'participant'}
            alsoParticipates={organizer && view.viewer.participantId !== null}
          />
          <StatusBadge status={view.status} />
        </div>
        <h1 className="break-words font-headline text-display-lg-mobile text-light-on-primary lg:text-headline-lg">
          {view.name}
        </h1>
        <p className="font-body text-body-md tabular-nums text-light-on-primary-container">
          Budget: <strong className="text-light-on-primary">{formatBudget(view.budget, ' – ')}</strong> ·{' '}
          {view.counts.active} active, {view.counts.withdrawn} withdrawn · Exchange on{' '}
          {formatDateTime(view.deadlines.exchangeAt, timeZone, { year: true })}
        </p>
        {view.description ? (
          <p className="max-w-3xl whitespace-pre-line font-body text-body-md text-light-on-primary-container">
            {view.description}
          </p>
        ) : null}
      </div>
      <Alert variant={banner.variant} icon={banner.icon} bold>
        <span className="inline-flex items-start gap-gutter-sm">
          {banner.pulse ? (
            <span
              aria-hidden="true"
              className="mt-1.5 h-2.5 w-2.5 shrink-0 animate-pulse rounded-full bg-warning motion-reduce:animate-none"
            />
          ) : null}
          <span data-testid="status-banner">{banner.text}</span>
        </span>
      </Alert>
    </section>
  )
}

function WorkspaceSkeleton() {
  return (
    <div className="flex flex-col gap-gutter-lg" aria-busy="true" aria-label="Loading exchange">
      <Skeleton className="h-5 w-40 bg-light-surface-container-lowest/40" />
      <Skeleton className="h-10 w-2/3 bg-light-surface-container-lowest/40" />
      <Skeleton className="h-14 rounded-md bg-light-surface-container-lowest/50" />
      <Skeleton className="h-12 rounded-lg bg-light-surface-container-lowest/70" />
      <div className="grid grid-cols-1 gap-gutter-lg lg:grid-cols-12">
        <Skeleton className="h-56 rounded-md bg-light-surface-container-lowest/70 lg:col-span-8" />
        <Skeleton className="h-56 rounded-md bg-light-surface-container-lowest/70 lg:col-span-4" />
      </div>
    </div>
  )
}
