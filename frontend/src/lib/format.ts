import type { Budget } from '../api/types'

/** Currencies offered when creating an exchange (sent as ISO codes). */
export const CURRENCIES = [
  { code: 'INR', label: 'INR (₹)' },
  { code: 'USD', label: 'USD ($)' },
  { code: 'EUR', label: 'EUR (€)' },
  { code: 'GBP', label: 'GBP (£)' },
  { code: 'AUD', label: 'AUD (A$)' },
] as const

/** The app's home currency: shown without its code, as in the samples ("₹500–₹1,000"). */
const HOME_CURRENCY = 'INR'

export function formatMoney(amount: number, currency: string): string {
  try {
    return new Intl.NumberFormat('en-US', {
      style: 'currency',
      currency,
      minimumFractionDigits: Number.isInteger(amount) ? 0 : 2,
      maximumFractionDigits: 2,
    }).format(amount)
  } catch {
    return `${amount} ${currency}`
  }
}

/** "₹500–₹1,000", "$25–$40 USD", "Up to £25 GBP", "No budget set". */
export function formatBudget(budget: Budget | null | undefined, separator = '–'): string {
  const currency = budget?.currency || HOME_CURRENCY
  const min = budget?.min ?? null
  const max = budget?.max ?? null
  const code = currency === HOME_CURRENCY ? '' : ` ${currency}`
  if (min !== null && max !== null) {
    if (min === max) return `${formatMoney(min, currency)}${code}`
    return `${formatMoney(min, currency)}${separator}${formatMoney(max, currency)}${code}`
  }
  if (max !== null) return `Up to ${formatMoney(max, currency)}${code}`
  if (min !== null) return `From ${formatMoney(min, currency)}${code}`
  return 'No budget set'
}

/** The browser's own zone, used when the profile still has the default "UTC". */
export function browserTimeZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  } catch {
    return 'UTC'
  }
}

function safeZone(timeZone: string | null | undefined): string {
  if (!timeZone) return 'UTC'
  try {
    new Intl.DateTimeFormat('en-US', { timeZone })
    return timeZone
  } catch {
    return 'UTC'
  }
}

/** Short zone name: "PST", "IST" or "GMT+5:30" when no abbreviation exists. */
export function zoneAbbreviation(date: Date, timeZone: string): string {
  const pick = (locale: string) =>
    new Intl.DateTimeFormat(locale, { timeZone, timeZoneName: 'short' })
      .formatToParts(date)
      .find((p) => p.type === 'timeZoneName')?.value ?? ''
  const us = pick('en-US')
  if (!us.startsWith('GMT') || us === 'GMT') return us
  const local = pick('en-IN')
  return local && !local.startsWith('GMT') ? local : us
}

/** UTC offset of a zone at a moment, as "UTC+05:30". */
export function zoneOffset(date: Date, timeZone: string): string {
  const part = new Intl.DateTimeFormat('en-US', { timeZone, timeZoneName: 'longOffset' })
    .formatToParts(date)
    .find((p) => p.type === 'timeZoneName')?.value
  if (!part || part === 'GMT') return 'UTC+00:00'
  return part.replace('GMT', 'UTC')
}

/** "24 Dec, 1:21 PM IST" (add the year with `year: true`). */
export function formatDateTime(
  iso: string | Date,
  timeZone?: string | null,
  options: { year?: boolean; zone?: boolean } = {},
): string {
  const date = typeof iso === 'string' ? new Date(iso) : iso
  if (Number.isNaN(date.getTime())) return ''
  const tz = safeZone(timeZone)
  const day = new Intl.DateTimeFormat('en-GB', {
    timeZone: tz,
    day: 'numeric',
    month: 'short',
    ...(options.year ? { year: 'numeric' } : {}),
  }).format(date)
  const time = new Intl.DateTimeFormat('en-US', {
    timeZone: tz,
    hour: 'numeric',
    minute: '2-digit',
    hour12: true,
  }).format(date)
  const zone = options.zone === false ? '' : ` ${zoneAbbreviation(date, tz)}`
  return `${day}, ${time}${zone}`
}

/** "24 Dec 2025" */
export function formatDate(iso: string, timeZone?: string | null): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  return new Intl.DateTimeFormat('en-GB', {
    timeZone: safeZone(timeZone),
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  }).format(date)
}

/** A span of milliseconds as "4h 12m", "3d 4h", "12m" or "less than a minute". */
export function formatSpan(ms: number): string {
  const minutes = Math.floor(Math.abs(ms) / 60_000)
  if (minutes < 1) return 'less than a minute'
  const days = Math.floor(minutes / 1440)
  const hours = Math.floor((minutes % 1440) / 60)
  const mins = minutes % 60
  if (days > 0) return hours ? `${days}d ${hours}h` : `${days}d`
  if (hours > 0) return mins ? `${hours}h ${mins}m` : `${hours}h`
  return `${mins}m`
}

/** "in 4h 12m" or "18m ago"; "just now" within a minute. */
export function formatRelative(iso: string, now: Date = new Date()): string {
  const diff = new Date(iso).getTime() - now.getTime()
  if (Number.isNaN(diff)) return ''
  if (Math.abs(diff) < 60_000) return 'just now'
  const span = formatSpan(diff).split(' ')[0] // the largest unit only, like the samples' "2h ago"
  return diff > 0 ? `in ${formatSpan(diff)}` : `${span} ago`
}

/** Durations in hours for hints, worded like the samples: "2 min", "24h", "72h", "5 days", "14 days". */
export function formatHours(h: number): string {
  if (h < 1) return `${Math.round(h * 60)} min`
  if (h > 72 && h % 24 === 0) return `${h / 24} days`
  return `${Number(h.toFixed(2))}h`
}
