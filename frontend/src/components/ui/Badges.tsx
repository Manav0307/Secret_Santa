import type { ExchangeStatus, Role } from '../../api/types'
import { cn } from '../../lib/cn'
import { roleLabel, STATUS_STYLES } from './styles'

const PILL = 'inline-flex items-center gap-1.5 rounded-full px-gutter-sm py-0.5 font-label text-label-sm'

export function StatusBadge({ status, className }: { status: ExchangeStatus; className?: string }) {
  const style = STATUS_STYLES[status] ?? { label: status, className: STATUS_STYLES.REGISTRATION.className }
  return (
    <span className={cn(PILL, style.className, className)} data-status={status}>
      {style.pulse ? (
        <span aria-hidden="true" className="h-2 w-2 rounded-full bg-warning animate-pulse motion-reduce:animate-none" />
      ) : null}
      <span>{style.label}</span>
    </span>
  )
}

export function RoleBadge({
  role,
  alsoParticipates = false,
  className,
}: {
  role: Role
  alsoParticipates?: boolean
  className?: string
}) {
  return (
    <span
      className={cn(
        PILL,
        role === 'organizer'
          ? 'bg-light-primary-container text-light-on-primary-container'
          : 'bg-light-surface-container text-light-on-surface-variant',
        className,
      )}
    >
      {roleLabel(role, alsoParticipates)}
    </span>
  )
}
