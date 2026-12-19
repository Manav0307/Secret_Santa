import type { ReactNode } from 'react'
import { Brand } from './Brand'
import { FestiveBackground } from './FestiveBackground'
import { Spinner } from '../ui/Spinner'

/** Crimson full-screen frame used by login, loading and error screens (samples 1 and 4). */
export function FullPage({ children, brand = true }: { children: ReactNode; brand?: boolean }) {
  return (
    <div className="relative flex min-h-screen flex-col items-center justify-center overflow-hidden bg-gradient-to-b from-light-primary to-light-primary-container px-gutter-lg py-section font-body text-light-on-background antialiased">
      <FestiveBackground />
      {brand ? (
        <div className="relative z-10 mb-gutter-lg flex w-full max-w-xl justify-center">
          <Brand to={null} />
        </div>
      ) : null}
      <div className="relative z-10 flex w-full flex-col items-center">{children}</div>
    </div>
  )
}

export function FullPageLoader({ label = 'Loading' }: { label?: string }) {
  return (
    <FullPage>
      <div className="flex items-center gap-gutter-sm font-label text-label-lg text-light-on-primary">
        <Spinner label={label} />
        <span>{label}…</span>
      </div>
    </FullPage>
  )
}
