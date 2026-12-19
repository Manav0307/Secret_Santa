import type { ExchangeStatus, Role } from '../../api/types'
import { cn } from '../../lib/cn'

// ---------------------------------------------------------------- buttons
export type ButtonVariant = 'primary' | 'secondary' | 'outline' | 'danger' | 'gold' | 'ghost'
export type ButtonSize = 'md' | 'sm'

const VARIANTS: Record<ButtonVariant, string> = {
  primary: 'bg-light-primary text-light-on-primary hover:bg-light-primary-container',
  secondary: 'bg-light-secondary text-light-on-secondary hover:opacity-90',
  outline:
    'border border-light-outline-variant bg-light-surface-container-lowest text-light-on-surface hover:bg-light-surface-container-low',
  danger: 'border border-light-error text-light-error bg-transparent hover:bg-light-error-container/40',
  gold: 'bg-gold text-on-gold hover:opacity-95',
  ghost: 'text-light-primary hover:underline',
}

const SIZES: Record<ButtonSize, string> = {
  md: 'min-h-[44px] px-gutter-lg py-gutter-sm',
  sm: 'min-h-[36px] px-gutter-md py-gutter-xs',
}

/** Button look from the samples; also used for links styled as buttons. */
export function buttonClasses(variant: ButtonVariant = 'primary', size: ButtonSize = 'md', fullWidth = false) {
  return cn(
    'inline-flex items-center justify-center gap-gutter-sm rounded font-label text-label-lg',
    'transition-colors duration-state-change ease-state-change',
    'focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-light-primary',
    'disabled:cursor-not-allowed disabled:opacity-60',
    VARIANTS[variant],
    variant === 'ghost' ? 'px-0 py-0' : SIZES[size],
    fullWidth && 'w-full',
  )
}

// ---------------------------------------------------------------- inputs
export const inputClasses = cn(
  'w-full rounded border border-light-outline-variant bg-light-surface-container-lowest',
  'px-gutter-md py-gutter-sm text-body-md text-light-on-surface placeholder:text-light-on-surface-variant',
  'focus:border-light-primary focus:outline-none focus:ring-2 focus:ring-light-primary/20',
  'disabled:cursor-not-allowed disabled:bg-light-surface-container-low disabled:text-light-on-surface-variant',
)

// ---------------------------------------------------------------- badges
export interface StatusStyle {
  label: string
  className: string
  pulse?: boolean
}

/** Colours from the samples (dashboard cards and workspace header). */
export const STATUS_STYLES: Record<ExchangeStatus, StatusStyle> = {
  REGISTRATION: { label: 'Registration', className: 'bg-light-surface-variant text-light-on-surface-variant' },
  PLANNING: { label: 'Planning', className: 'bg-light-surface-variant text-light-on-surface-variant' },
  DRAW_READY: { label: 'Draw ready', className: 'bg-gold-container text-on-gold-container' },
  RESOLUTION_PENDING: {
    label: 'Resolution pending',
    className: 'bg-warning-container text-on-warning-container',
    pulse: true,
  },
  FINALIZED: { label: 'Finalized', className: 'bg-success-container text-on-success-container' },
  COMPLETED: { label: 'Completed', className: 'bg-success-container text-on-success-container' },
  CANCELLED: { label: 'Cancelled', className: 'bg-light-surface-variant text-light-on-surface-variant' },
  DISMISSED: { label: 'Dismissed', className: 'bg-light-error-container text-light-on-error-container' },
}

/** "Organizer", "Participant", or "Organizer & Participant" when the organizer also takes part. */
export function roleLabel(role: Role, alsoParticipates: boolean): string {
  if (role === 'organizer') return alsoParticipates ? 'Organizer & Participant' : 'Organizer'
  return 'Participant'
}
