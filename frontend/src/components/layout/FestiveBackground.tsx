import { useState } from 'react'
import { makeAccents } from './festiveAccents'

/** Full-bleed snow and twinkles behind the page. Decorative only; still under reduced motion. */
export function FestiveBackground() {
  const [accents] = useState(() => makeAccents())
  return (
    <div
      aria-hidden="true"
      data-testid="festive-bg"
      className="pointer-events-none absolute inset-0 overflow-hidden"
    >
      {accents.map((a) => (
        <span key={a.key} className={a.className} style={a.style}>
          {a.icon ?? null}
        </span>
      ))}
    </div>
  )
}
