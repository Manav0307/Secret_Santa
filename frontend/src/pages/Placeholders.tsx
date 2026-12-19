import { Link, useParams } from 'react-router'
import { useMe } from '../api/me'
import { buttonClasses } from '../components/ui/styles'
import { EmptyState } from '../components/ui/Feedback'
import { Icon } from '../components/ui/Icon'

/*
 * Temporary screens. Phase 8.2 replaces the dashboard, create and invite pages; phase 8.3 the
 * workspace. They already sit inside the real shell and routes.
 */

export function DashboardPage() {
  const me = useMe()
  const limits = me.data?.limits
  return (
    <>
      <section className="relative flex flex-col justify-between gap-gutter-md overflow-hidden rounded-xl border-2 border-gold bg-light-secondary p-gutter-lg text-light-on-secondary shadow-lg sm:flex-row sm:items-end sm:p-gutter-xl">
        <div aria-hidden="true" className="pointer-events-none absolute inset-0 overflow-hidden">
          <Icon name="park" className="absolute -bottom-6 -right-4 text-[132px] text-white/10" />
          <Icon name="ac_unit" className="absolute right-1/4 top-4 text-[22px] text-gold-container/30" />
        </div>
        <div className="relative z-10 flex flex-col gap-gutter-xs">
          <span className="inline-flex items-center gap-1.5 self-start rounded-full bg-gold px-gutter-md py-1 font-label text-label-sm font-bold uppercase tracking-wide text-on-gold shadow-sm">
            <Icon name="park" className="text-[14px]" />
            <span>Merry Christmas · Season {new Date().getFullYear()}</span>
          </span>
          <h1 className="mt-1 font-headline text-display-lg-mobile text-light-on-secondary lg:text-display-lg">
            My Exchanges
          </h1>
          <p className="max-w-2xl font-body text-body-lg text-light-on-secondary/90">
            Welcome{me.data ? `, ${me.data.displayName}` : ''}. Manage exchanges you organize and track your private
            Secret Santa assignments.
          </p>
        </div>
        <Link
          to="/create"
          className={`${buttonClasses('outline')} relative z-10 self-start border-2 border-gold font-bold text-light-secondary shadow-md hover:bg-gold-container sm:self-auto`}
        >
          <Icon name="add" className="text-[18px]" />
          <span>Create Exchange</span>
        </Link>
      </section>
      {limits ? (
        <p className="font-body text-body-md tabular-nums text-light-on-primary-container">
          Active limits:{' '}
          <span className="font-bold text-light-on-primary">
            {limits.organizedActive} / {limits.organizedMax}
          </span>{' '}
          organized ·{' '}
          <span className="font-bold text-light-on-primary">
            {limits.participatingActive} / {limits.participatingMax}
          </span>{' '}
          participating
        </p>
      ) : null}
      <EmptyState icon="construction" title="Your exchanges will appear here">
        The exchange list, notifications and profile settings are being built.
      </EmptyState>
    </>
  )
}

export function CreateExchangePage() {
  return (
    <EmptyState icon="celebration" title="Create a new exchange">
      The create-exchange form is being built.
    </EmptyState>
  )
}

export function WorkspacePage() {
  const { id } = useParams()
  return (
    <EmptyState icon="card_giftcard" title="Exchange workspace">
      The workspace for exchange <span className="font-mono">{id}</span> is being built.
    </EmptyState>
  )
}

export function InvitePage() {
  return (
    <EmptyState icon="mail" title="Your invitation">
      Invitation previews and joining are being built.
    </EmptyState>
  )
}
