import { useCallback, useMemo, useRef, useState, type ReactNode } from 'react'
import { cn } from '../../lib/cn'
import { Icon } from './Icon'
import { ToastContext, type ToastApi, type ToastKind } from './toast'

interface ToastItem {
  id: number
  message: string
  kind: ToastKind
}

const STYLE: Record<ToastKind, { className: string; icon: string }> = {
  success: { className: 'bg-success-container text-on-success-container border-success/30', icon: 'check_circle' },
  error: { className: 'bg-light-error-container text-light-on-error-container border-light-error/30', icon: 'error' },
  info: { className: 'bg-light-surface-container-lowest text-light-on-surface border-light-outline-variant', icon: 'info' },
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([])
  const nextId = useRef(1)

  const dismiss = useCallback((id: number) => setToasts((all) => all.filter((t) => t.id !== id)), [])

  const show = useCallback(
    (message: string, kind: ToastKind = 'info') => {
      const id = nextId.current++
      setToasts((all) => [...all.slice(-2), { id, message, kind }])
      window.setTimeout(() => dismiss(id), kind === 'error' ? 8000 : 5000)
    },
    [dismiss],
  )

  const api = useMemo<ToastApi>(() => ({ show }), [show])

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div
        aria-live="polite"
        className="pointer-events-none fixed inset-x-0 bottom-0 z-[60] flex flex-col items-center gap-gutter-sm p-gutter-md"
      >
        {toasts.map((t) => (
          <div
            key={t.id}
            role={t.kind === 'error' ? 'alert' : 'status'}
            className={cn(
              'pointer-events-auto flex w-full max-w-md items-start gap-gutter-sm rounded-md border p-gutter-md shadow-md',
              STYLE[t.kind].className,
            )}
          >
            <Icon name={STYLE[t.kind].icon} className="mt-0.5 shrink-0 text-[20px]" />
            <p className="flex-1 font-body text-body-md">{t.message}</p>
            <button type="button" onClick={() => dismiss(t.id)} aria-label="Dismiss" className="shrink-0">
              <Icon name="close" className="text-[18px]" />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  )
}
