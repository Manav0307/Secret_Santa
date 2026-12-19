import { Link } from 'react-router'
import type { MyExchange } from '../../api/types'
import { cardSubtitle, deadlineLine, participantCounts } from '../../features/exchanges/cardText'
import { cn } from '../../lib/cn'
import { formatBudget } from '../../lib/format'
import { RoleBadge, StatusBadge } from '../ui/Badges'
import { Icon } from '../ui/Icon'

/** One exchange on the dashboard (sample 2). COMPLETED and CANCELLED use the sample's muted look. */
export function ExchangeCard({ exchange, timeZone }: { exchange: MyExchange; timeZone: string }) {
  const muted = exchange.status === 'COMPLETED' || exchange.status === 'CANCELLED'
  const subtitle = cardSubtitle(exchange, timeZone)
  const line = deadlineLine(exchange, timeZone)
  const { active, pending } = participantCounts(exchange)
  const budget = formatBudget(exchange.budget)

  return (
    <Link
      to={`/exchanges/${exchange.id}`}
      data-testid="exchange-card"
      data-status={exchange.status}
      className={cn(
        'flex h-full flex-col justify-between gap-gutter-md rounded-md border border-light-outline-variant p-gutter-lg',
        'transition-[transform,box-shadow] duration-state-change ease-state-change hover:-translate-y-0.5 motion-reduce:hover:translate-y-0',
        'focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-gold',
        muted
          ? 'bg-light-surface-container-low hover:shadow-sm'
          : 'bg-light-surface-container-lowest shadow-sm hover:border-light-primary hover:shadow-md',
      )}
    >
      <div className="flex flex-col gap-gutter-sm">
        <div className="flex items-start justify-between gap-gutter-sm">
          <RoleBadge role={exchange.role} alsoParticipates={exchange.participantId !== null} />
          <StatusBadge status={exchange.status} />
        </div>
        <h2 className="break-words font-title text-title-lg text-light-on-surface">{exchange.name}</h2>
        <p
          className={cn(
            'font-body text-body-md',
            subtitle.tone === 'danger' ? 'font-bold text-light-error' : 'text-light-on-surface-variant',
          )}
        >
          {subtitle.text}
        </p>
      </div>

      {muted ? (
        <div className="flex items-center justify-between border-t border-light-outline-variant pt-gutter-sm text-body-md tabular-nums text-light-on-surface-variant">
          <span>
            {active} {active === 1 ? 'participant' : 'participants'}
          </span>
          <span className="font-mono text-mono-md">{budget}</span>
        </div>
      ) : (
        <div className="flex flex-col gap-gutter-xs border-t border-light-outline-variant pt-gutter-sm text-body-md text-light-on-surface-variant">
          <div className="flex items-center justify-between gap-gutter-sm tabular-nums">
            <span className="inline-flex items-center gap-1">
              <Icon name="group" className="text-[16px]" />
              {active} active
              {exchange.status === 'REGISTRATION' && pending > 0 ? ` · ${pending} joined` : ''}
              {exchange.status === 'DISMISSED' && exchange.terminalReason === 'NOT_ENOUGH_PARTICIPANTS' ? ' (min 3)' : ''}
            </span>
            <span className="font-mono text-mono-md text-light-on-surface">{budget}</span>
          </div>
          <div
            className={cn(
              'flex items-center gap-1',
              line.tone === 'warning' ? 'font-bold text-warning' : 'text-light-on-surface-variant',
            )}
          >
            <Icon name={line.icon} className="text-[16px]" />
            <span>{line.text}</span>
          </div>
        </div>
      )}
    </Link>
  )
}
