import { useId, useRef, type KeyboardEvent, type ReactNode } from 'react'
import { cn } from '../../lib/cn'
import { Icon } from './Icon'

export interface TabItem {
  id: string
  label: string
  icon?: string
}

/** The workspace tab bar from sample 5, with arrow-key / Home / End navigation. */
export function Tabs({
  items,
  value,
  onChange,
  label,
  children,
}: {
  items: TabItem[]
  value: string
  onChange: (id: string) => void
  label: string
  /** The active panel's content. */
  children: ReactNode
}) {
  const baseId = useId()
  const refs = useRef<Record<string, HTMLButtonElement | null>>({})

  function onKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    const index = items.findIndex((t) => t.id === value)
    let next = -1
    if (event.key === 'ArrowRight') next = (index + 1) % items.length
    else if (event.key === 'ArrowLeft') next = (index - 1 + items.length) % items.length
    else if (event.key === 'Home') next = 0
    else if (event.key === 'End') next = items.length - 1
    if (next < 0) return
    event.preventDefault()
    const id = items[next].id
    onChange(id)
    refs.current[id]?.focus()
  }

  return (
    <div>
      <div
        role="tablist"
        aria-label={label}
        className="flex items-center gap-gutter-xs overflow-x-auto rounded-lg border border-gold/50 bg-light-surface-container-lowest px-gutter-sm pb-px shadow-sm"
      >
        {items.map((tab) => {
          const selected = tab.id === value
          return (
            <button
              key={tab.id}
              ref={(el) => {
                refs.current[tab.id] = el
              }}
              role="tab"
              type="button"
              id={`${baseId}-tab-${tab.id}`}
              aria-selected={selected}
              aria-controls={`${baseId}-panel`}
              tabIndex={selected ? 0 : -1}
              onClick={() => onChange(tab.id)}
              onKeyDown={onKeyDown}
              className={cn(
                'inline-flex items-center gap-gutter-xs whitespace-nowrap border-b-2 px-gutter-md py-gutter-sm font-label text-label-lg',
                selected
                  ? 'border-light-primary text-light-primary'
                  : 'border-transparent text-light-on-surface-variant hover:text-light-on-surface',
              )}
            >
              {tab.icon ? <Icon name={tab.icon} className="text-[18px]" /> : null}
              <span>{tab.label}</span>
            </button>
          )
        })}
      </div>
      <div
        role="tabpanel"
        id={`${baseId}-panel`}
        aria-labelledby={`${baseId}-tab-${value}`}
        tabIndex={0}
        className="pt-gutter-lg focus:outline-none"
      >
        {children}
      </div>
    </div>
  )
}
