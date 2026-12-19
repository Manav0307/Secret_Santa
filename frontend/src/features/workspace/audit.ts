import type { AuditEntry } from '../../api/types'

const INCIDENT_TYPES: Record<string, string> = {
  CANT_PARTICIPATE: 'unable to participate',
  GIFT_PROBLEM: 'gift or delivery problem',
  OTHER: 'other issue',
}

const num = (v: unknown) => (typeof v === 'number' ? v : Number(v))

/** A one-line, non-sensitive summary of an audit event (never names who restricts whom). */
export function auditSummary(entry: AuditEntry): string {
  const m = entry.metadata ?? {}
  const who = entry.actorName
  switch (entry.eventType) {
    case 'EXCHANGE_CREATED':
      return `Exchange created by ${who}`
    case 'EXCHANGE_UPDATED': {
      const fields = Array.isArray(m.fields) ? (m.fields as string[]) : []
      return fields.length ? `${who} changed ${fields.join(', ')}` : `${who} updated the exchange`
    }
    case 'PARTICIPANT_JOINED':
      return `${who} joined`
    case 'PARTICIPANT_REJOINED':
      return `${who} rejoined`
    case 'PARTICIPANT_CONFIRMED':
      return `${who} confirmed their participation`
    case 'PARTICIPANT_WITHDREW':
      return m.phase === 'planning' ? `${who} withdrew; redraw queued` : `${who} withdrew`
    case 'PARTICIPANT_REMOVED':
      return `${who} removed a participant`
    case 'INVITE_ROTATED':
      return `${who} rotated the invite link`
    case 'RESTRICTION_ADDED':
      return 'A restriction was added'
    case 'RESTRICTION_REMOVED':
      return 'A restriction was removed'
    case 'WISHLIST_UPDATED':
      return `${who} updated their wishlist (${num(m.itemCount) || 0} items)`
    case 'DRAW_REQUESTED':
      return m.mode === 'organizer' ? `${who} started the draw` : 'The draw started automatically'
    case 'DRAW_CREATED': {
      const v = num(m.version)
      const count = num(m.participantCount)
      const changed = m.changedCount === null || m.changedCount === undefined ? null : num(m.changedCount)
      const base = `Draw v${v} generated (${count} active)`
      return changed !== null ? `${base}; ${changed} matches changed` : base
    }
    case 'STATUS_CHANGED':
      return `${String(m.from ?? '?')} → ${String(m.to ?? '?')}`
    case 'CONSENT_ROUND_STARTED':
      return `Consent round ${num(m.round)} started (${num(m.proposalCount)} requests)`
    case 'CONSENT_ROUND_CLOSED':
      return `Consent round ${num(m.round)} closed: ${num(m.accepted) || 0} accepted, ${num(m.declined) || 0} declined, ${num(m.expired) || 0} expired`
    case 'CONSENT_ROUND_APPROVED':
      return `Consent round ${num(m.round)} approved; ${num(m.relaxedCount) || 0} restrictions relaxed`
    case 'RESOLUTION_UNDETERMINED':
      return 'The solver ran out of time; it will retry automatically'
    case 'RESOLUTION_OUT_OF_TIME':
      return 'Not enough time left for another consent round'
    case 'INCIDENT_REPORTED':
      return `${who} reported an issue (${INCIDENT_TYPES[String(m.type)] ?? 'issue'})`
    case 'INCIDENT_UPDATED':
      return `${who} marked an issue ${String(m.status ?? 'updated')}`
    default:
      return entry.eventType
        .toLowerCase()
        .replace(/_/g, ' ')
        .replace(/^\w/, (c) => c.toUpperCase())
  }
}
