import type { ReactNode } from 'react'
import { cn } from '../../lib/cn'
import { Icon } from './Icon'

export type AlertVariant = 'warning' | 'success' | 'error' | 'info'

const STYLES: Record<AlertVariant, { className: string; icon: string }> = {
  warning: { className: 'bg-warning-container text-on-warning-container border-gold/40', icon: 'warning' },
  success: { className: 'bg-success-container text-on-success-container border-success/30', icon: 'verified' },
  error: {
    className: 'bg-light-error-container text-light-on-error-container border-light-error/30',
    icon: 'cancel',
  },
  info: {
    className: 'bg-light-surface-container-low text-light-on-surface border-light-outline-variant',
    icon: 'info',
  },
}

export function Alert({
  variant = 'info',
  icon,
  children,
  className,
  bold = false,
}: {
  variant?: AlertVariant
  icon?: string
  children: ReactNode
  className?: string
  bold?: boolean
}) {
  const style = STYLES[variant]
  return (
    <div
      role={variant === 'error' || variant === 'warning' ? 'alert' : 'status'}
      className={cn('flex items-start gap-gutter-sm rounded-md border p-gutter-md', style.className, className)}
    >
      <Icon name={icon ?? style.icon} className="mt-0.5 shrink-0 text-[20px]" />
      <div className={cn('font-body text-body-md', bold && 'font-bold')}>{children}</div>
    </div>
  )
}
