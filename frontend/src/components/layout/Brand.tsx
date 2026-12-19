import { Link } from 'react-router'
import { cn } from '../../lib/cn'
import { Icon } from '../ui/Icon'

/** The "Secret Santa" mark from the samples' header. */
export function Brand({ to = '/', large = false, className }: { to?: string | null; large?: boolean; className?: string }) {
  const content = (
    <>
      <span
        className={cn(
          'flex items-center justify-center rounded-md border border-gold/60 bg-light-surface-container-lowest text-light-primary shadow-sm',
          large ? 'h-10 w-10' : 'h-9 w-9',
        )}
      >
        <Icon name="redeem" className={large ? 'text-[22px]' : 'text-[20px]'} />
      </span>
      <span className="font-headline text-headline-md tracking-tight text-light-on-primary">Secret Santa</span>
    </>
  )
  const classes = cn('inline-flex items-center gap-gutter-sm text-light-on-primary', className)
  return to ? (
    <Link to={to} className={classes} aria-label="Secret Santa home">
      {content}
    </Link>
  ) : (
    <span className={classes}>{content}</span>
  )
}
