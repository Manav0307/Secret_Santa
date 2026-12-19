import { cn } from '../../lib/cn'

/** A Material Symbols Outlined icon (decorative unless a label is given). */
export function Icon({ name, className, label }: { name: string; className?: string; label?: string }) {
  return (
    <span
      className={cn('material-symbols-outlined select-none', className)}
      aria-hidden={label ? undefined : true}
      role={label ? 'img' : undefined}
      aria-label={label}
    >
      {name}
    </span>
  )
}
