import type { ReactNode } from 'react'
import { cn } from '../../lib/cn'
import { Icon } from './Icon'

export function Skeleton({ className }: { className?: string }) {
  return (
    <div
      aria-hidden="true"
      className={cn('animate-pulse rounded bg-light-surface-container motion-reduce:animate-none', className)}
    />
  )
}

export function EmptyState({
  icon = 'redeem',
  title,
  children,
  action,
  className,
}: {
  icon?: string
  title: ReactNode
  children?: ReactNode
  action?: ReactNode
  className?: string
}) {
  return (
    <div
      className={cn(
        'flex flex-col items-center gap-gutter-md rounded-xl border border-light-outline-variant bg-light-surface-container-lowest p-gutter-xl text-center',
        className,
      )}
    >
      <span className="flex h-14 w-14 items-center justify-center rounded-full bg-gold-container text-on-gold-container">
        <Icon name={icon} className="text-[28px]" />
      </span>
      <h2 className="font-headline text-headline-md text-light-on-surface">{title}</h2>
      {children ? <div className="max-w-md font-body text-body-md text-light-on-surface-variant">{children}</div> : null}
      {action}
    </div>
  )
}
