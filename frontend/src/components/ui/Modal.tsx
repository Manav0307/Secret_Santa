import { useId, useRef, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { cn } from '../../lib/cn'
import { Icon } from './Icon'
import { useFocusTrap } from './useFocusTrap'

export interface ModalProps {
  open: boolean
  title: ReactNode
  onClose: () => void
  children: ReactNode
  footer?: ReactNode
  size?: 'md' | 'lg'
  /** Disables closing by Esc / backdrop / close button (e.g. while saving). */
  dismissible?: boolean
}

/** The samples' centered dialog (profile settings modal style). */
export function Modal({ open, title, onClose, children, footer, size = 'md', dismissible = true }: ModalProps) {
  const ref = useRef<HTMLDivElement>(null)
  const titleId = useId()
  useFocusTrap(ref, open, dismissible ? onClose : undefined)
  if (!open) return null

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-light-on-surface/40 p-gutter-md"
      onMouseDown={(e) => {
        if (dismissible && e.target === e.currentTarget) onClose()
      }}
    >
      <div
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className={cn(
          'flex max-h-[90vh] w-full flex-col overflow-hidden rounded-lg border border-light-outline-variant bg-light-surface-container-lowest text-light-on-surface shadow-xl',
          size === 'lg' ? 'max-w-2xl' : 'max-w-lg',
        )}
      >
        <header className="flex items-center justify-between gap-gutter-md border-b border-light-outline-variant p-gutter-lg">
          <h2 id={titleId} className="font-headline text-headline-md text-light-on-surface">
            {title}
          </h2>
          {dismissible ? (
            <button
              type="button"
              onClick={onClose}
              aria-label="Close"
              className="flex h-9 w-9 items-center justify-center rounded-full hover:bg-light-surface-container-low"
            >
              <Icon name="close" className="text-[20px]" />
            </button>
          ) : null}
        </header>
        <div className="overflow-y-auto p-gutter-lg">{children}</div>
        {footer ? (
          <footer className="flex flex-wrap items-center justify-end gap-gutter-sm border-t border-light-outline-variant p-gutter-lg">
            {footer}
          </footer>
        ) : null}
      </div>
    </div>,
    document.body,
  )
}
