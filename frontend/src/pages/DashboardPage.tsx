import { useState } from 'react'
import { Link } from 'react-router'
import { friendlyMessage } from '../api/errors'
import { useMyExchanges } from '../api/exchanges'
import { useMe } from '../api/me'
import type { MyExchange, Role } from '../api/types'
import { ExchangeCard } from '../components/exchanges/ExchangeCard'
import { Alert } from '../components/ui/Alert'
import { Button } from '../components/ui/Button'
import { EmptyState, Skeleton } from '../components/ui/Feedback'
import { Icon } from '../components/ui/Icon'
import { buttonClasses } from '../components/ui/styles'
import { useViewerTimeZone } from '../features/viewerTimeZone'
import { cn } from '../lib/cn'

type Filter = 'all' | Role

const FILTERS: Array<{ id: Filter; label: string }> = [
  { id: 'all', label: 'All' },
  { id: 'organizer', label: 'Organizing' },
  { id: 'participant', label: 'Participating' },
]

/** My Exchanges (sample 2). */
export function DashboardPage() {
  const me = useMe()
  const exchanges = useMyExchanges()
  const timeZone = useViewerTimeZone()
  const [filter, setFilter] = useState<Filter>('all')

  const items: MyExchange[] = exchanges.data?.pages.flatMap((p) => p.items) ?? []
  const counts = {
    all: items.length,
    organizer: items.filter((e) => e.role === 'organizer').length,
    participant: items.filter((e) => e.role === 'participant').length,
  }
  const shown = filter === 'all' ? items : items.filter((e) => e.role === filter)
  const limits = me.data?.limits

  return (
    <>
      <Hero />

      <section className="flex flex-wrap items-center justify-between gap-gutter-md border-b border-gold/30 pb-gutter-md">
        <div className="flex flex-wrap items-center gap-gutter-xs" role="group" aria-label="Filter exchanges by role">
          {FILTERS.map((f) => (
            <button
              key={f.id}
              type="button"
              onClick={() => setFilter(f.id)}
              aria-pressed={filter === f.id}
              className={cn(
                'rounded-full px-gutter-md py-gutter-xs font-label text-label-lg transition-colors duration-state-change',
                filter === f.id
                  ? 'bg-gold font-bold text-on-gold shadow-sm'
                  : 'border border-white/25 bg-light-primary-container/80 text-light-on-primary hover:bg-light-primary',
              )}
            >
              {f.label} ({counts[f.id]}
              {exchanges.hasNextPage ? '+' : ''})
            </button>
          ))}
        </div>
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
      </section>

      {exchanges.isPending ? (
        <section aria-busy="true" aria-label="Loading exchanges" className="grid grid-cols-1 gap-gutter-lg md:grid-cols-2 lg:grid-cols-3">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-56 rounded-md bg-light-surface-container-lowest/70" />
          ))}
        </section>
      ) : exchanges.isError ? (
        <Alert variant="error">
          {friendlyMessage(exchanges.error)}{' '}
          <button type="button" className="font-bold underline" onClick={() => void exchanges.refetch()}>
            Try again
          </button>
        </Alert>
      ) : items.length === 0 ? (
        <EmptyState
          icon="redeem"
          title="No exchanges yet"
          action={
            <Link to="/create" className={buttonClasses('secondary')}>
              <Icon name="add" className="text-[18px]" />
              <span>Create Exchange</span>
            </Link>
          }
        >
          Create an exchange for your group, or open an invite link someone shared with you to join theirs.
        </EmptyState>
      ) : (
        <>
          {shown.length === 0 ? (
            <EmptyState icon="filter_alt" title="Nothing here">
              {filter === 'organizer' ? "You don't organize any exchanges yet." : "You aren't taking part in anyone else's exchange yet."}
            </EmptyState>
          ) : (
            <section className="grid grid-cols-1 items-stretch gap-gutter-lg md:grid-cols-2 lg:grid-cols-3">
              {shown.map((ex) => (
                <ExchangeCard key={ex.id} exchange={ex} timeZone={timeZone} />
              ))}
            </section>
          )}
          {exchanges.hasNextPage ? (
            <div className="flex justify-center">
              <Button
                variant="outline"
                onClick={() => void exchanges.fetchNextPage()}
                loading={exchanges.isFetchingNextPage}
              >
                Load more
              </Button>
            </div>
          ) : null}
        </>
      )}
    </>
  )
}

function Hero() {
  return (
    <section className="relative flex flex-col justify-between gap-gutter-md overflow-hidden rounded-xl border-2 border-gold bg-light-secondary p-gutter-lg text-light-on-secondary shadow-lg sm:flex-row sm:items-end sm:p-gutter-xl">
      <div aria-hidden="true" className="pointer-events-none absolute inset-0 overflow-hidden">
        <Icon name="park" className="absolute -bottom-6 -right-4 select-none text-[132px] text-white/10" />
        <Icon name="ac_unit" className="absolute right-1/4 top-4 select-none text-[22px] text-gold-container/30" />
      </div>
      <div className="relative z-10 flex flex-col gap-gutter-xs">
        <span className="inline-flex items-center gap-1.5 self-start rounded-full bg-gold px-gutter-md py-1 font-label text-label-sm font-bold uppercase tracking-wide text-on-gold shadow-sm">
          <Icon name="park" className="text-[14px]" />
          <span>Merry Christmas · Season {new Date().getFullYear()}</span>
        </span>
        <h1 className="mt-1 font-headline text-display-lg-mobile text-light-on-secondary lg:text-display-lg">My Exchanges</h1>
        <p className="max-w-2xl font-body text-body-lg text-light-on-secondary/90">
          Manage exchanges you organize and track your private Secret Santa assignments.
        </p>
      </div>
      <Link
        to="/create"
        className={cn(
          buttonClasses('outline'),
          'relative z-10 self-start border-2 border-gold font-bold text-light-secondary shadow-md hover:bg-gold-container sm:self-auto',
        )}
      >
        <Icon name="add" className="text-[18px]" />
        <span>Create Exchange</span>
      </Link>
    </section>
  )
}
