import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { cn } from '../../lib/cn'
import { Icon } from './Icon'
import { useFocusTrap } from './useFocusTrap'

export interface DrawerProps {
  open: boolean
  onClose: () => void
  side: 'left' | 'right'
  title: ReactNode
  /** Extra content next to the title (e.g. the unread count). */
  titleAside?: ReactNode
  children: ReactNode
  className?: string
}

/** Slide-over panel from the samples (notifications on the right, mobile nav on the left). */
export function Drawer(props: DrawerProps) {
  // Mounting the panel only while open lets it slide in fresh every time.
  return props.open ? createPortal(<DrawerPanel {...props} />, document.body) : null
}

function DrawerPanel({ onClose, side, title, titleAside, children, className }: DrawerProps) {
  const ref = useRef<HTMLElement>(null)
  const titleId = useId()
  const [shown, setShown] = useState(false)
  useFocusTrap(ref, true, onClose)

  useEffect(() => {
    const frame = requestAnimationFrame(() => setShown(true))
    return () => cancelAnimationFrame(frame)
  }, [])

  const hidden = side === 'left' ? '-translate-x-full' : 'translate-x-full'

  return (
    <div
      className={cn('fixed inset-0 z-40 flex bg-light-on-surface/40', side === 'left' ? 'justify-start' : 'justify-end')}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <aside
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className={cn(
          'flex min-h-screen flex-col bg-light-surface-container-lowest text-light-on-surface shadow-xl',
          'transition-transform duration-surface-enter ease-surface-enter motion-reduce:transition-none',
          side === 'left' ? 'w-72 border-r' : 'w-full max-w-md border-l',
          'border-light-outline-variant',
          shown ? 'translate-x-0' : hidden,
          className,
        )}
      >
        <header className="flex items-center justify-between gap-gutter-sm border-b border-light-outline-variant p-gutter-lg">
          <div className="flex items-center gap-gutter-sm">
            <h2 id={titleId} className="font-headline text-headline-md text-light-on-surface">
              {title}
            </h2>
            {titleAside}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="flex h-9 w-9 items-center justify-center rounded-full hover:bg-light-surface-container-low"
          >
            <Icon name="close" className="text-[20px]" />
          </button>
        </header>
        <div className="flex flex-1 flex-col gap-gutter-md overflow-y-auto p-gutter-lg">{children}</div>
      </aside>
    </div>
  )
}
