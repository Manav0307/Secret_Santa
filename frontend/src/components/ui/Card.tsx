import type { HTMLAttributes, ReactNode } from 'react'
import { cn } from '../../lib/cn'

export function Card({
  className,
  children,
  as: Tag = 'article',
  ...rest
}: HTMLAttributes<HTMLElement> & { as?: 'article' | 'section' | 'div' | 'aside'; children: ReactNode }) {
  return (
    <Tag
      className={cn(
        'flex flex-col gap-gutter-md rounded-md border border-light-outline-variant bg-light-surface-container-lowest p-gutter-lg',
        className,
      )}
      {...rest}
    >
      {children}
    </Tag>
  )
}

export function CardTitle({ children, className }: { children: ReactNode; className?: string }) {
  return <h2 className={cn('font-headline text-headline-md text-light-on-surface', className)}>{children}</h2>
}
