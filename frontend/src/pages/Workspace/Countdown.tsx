import { useEffect, useState } from 'react'
import { formatCountdown, isUrgent, tickInterval } from '../../features/workspace/countdown'
import { cn } from '../../lib/cn'
import { Icon } from '../../components/ui/Icon'

/** A live "14h 22m left" pill (sample 5's consent timer). Ticks every second in the last hour. */
export function Countdown({ to, className }: { to: string; className?: string }) {
  const target = new Date(to).getTime()
  const [now, setNow] = useState(() => Date.now())
  const left = target - now

  useEffect(() => {
    if (!(left > 0)) return
    const timer = window.setTimeout(() => setNow(Date.now()), Math.min(tickInterval(left), left))
    return () => window.clearTimeout(timer)
  }, [left])

  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-full px-gutter-sm py-0.5 font-mono text-label-sm tabular-nums',
        left <= 0
          ? 'bg-light-surface-variant text-light-on-surface-variant'
          : isUrgent(left)
            ? 'bg-light-error-container text-light-on-error-container'
            : 'bg-warning-container text-on-warning-container',
        className,
      )}
    >
      <Icon name="timer" className="text-[14px]" />
      <span>{formatCountdown(left)}</span>
    </span>
  )
}
