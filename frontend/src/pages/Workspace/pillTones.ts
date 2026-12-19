import type { PillTone } from './Pill'

export const PARTICIPATION_TONES: Record<string, PillTone> = {
  active: 'success',
  joined: 'gold',
  withdrawn: 'muted',
  removed: 'error',
}

export const RESTRICTION_TONES: Record<string, PillTone> = {
  active: 'success',
  relaxed: 'gold',
}

export const INCIDENT_TONES: Record<string, PillTone> = {
  open: 'warning',
  acknowledged: 'gold',
  resolved: 'success',
}

export const RISK_TONES: Record<string, PillTone> = {
  LOW: 'success',
  MEDIUM: 'warning',
  HIGH: 'error',
}
