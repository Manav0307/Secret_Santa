import type { ReactNode } from 'react'
import { cn } from '../../lib/cn'

export type PillTone = 'success' | 'gold' | 'warning' | 'error' | 'muted' | 'neutral'

const TONES: Record<PillTone, string> = {
  success: 'bg-success-container text-on-success-container',
  gold: 'bg-gold-container text-on-gold-container',
  warning: 'bg-warning-container text-on-warning-container',
  error: 'bg-light-error-container text-light-on-error-container',
  muted: 'bg-light-surface-variant text-light-on-surface-variant',
  neutral: 'bg-light-surface-container text-light-on-surface-variant',
}

/** The samples' small rounded status pill. */
export function Pill({ tone = 'neutral', children, className }: { tone?: PillTone; children: ReactNode; className?: string }) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 whitespace-nowrap rounded-full px-gutter-sm py-0.5 font-label text-label-sm',
        TONES[tone],
        className,
      )}
    >
      {children}
    </span>
  )
}
