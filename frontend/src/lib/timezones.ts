import { zoneOffset } from './format'

const FALLBACK = [
  'UTC',
  'Asia/Kolkata',
  'America/Los_Angeles',
  'America/New_York',
  'Europe/London',
  'Australia/Sydney',
]

let cache: string[] | null = null

/** Every IANA zone the browser knows, plus UTC. */
export function allTimeZones(): string[] {
  if (cache) return cache
  let zones: string[]
  try {
    zones = Intl.supportedValuesOf('timeZone')
  } catch {
    zones = []
  }
  cache = Array.from(new Set(['UTC', ...(zones.length ? zones : FALLBACK)]))
  return cache
}

export interface ZoneOption {
  value: string
  label: string
}

/** Options for a <select>: "Asia/Kolkata (UTC+05:30)". `include` keeps a saved value that
 *  this browser names differently (e.g. Asia/Kolkata vs Asia/Calcutta). */
export function timeZoneOptions(include: Array<string | null | undefined> = [], now: Date = new Date()): ZoneOption[] {
  const zones = [...allTimeZones()]
  for (const z of include) if (z && !zones.includes(z)) zones.push(z)
  return zones.map((value) => {
    let offset: string
    try {
      offset = zoneOffset(now, value)
    } catch {
      offset = ''
    }
    return { value, label: offset ? `${value} (${offset})` : value }
  })
}
