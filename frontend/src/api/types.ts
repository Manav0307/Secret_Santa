/**
 * Response and request shapes of the Secret Santa API, mirrored from the backend handlers
 * (backend/functions/api_*). Timestamps are ISO-8601 UTC strings; money values are numbers.
 */

export type ExchangeStatus =
  | 'REGISTRATION'
  | 'PLANNING'
  | 'DRAW_READY'
  | 'RESOLUTION_PENDING'
  | 'FINALIZED'
  | 'COMPLETED'
  | 'CANCELLED'
  | 'DISMISSED'

export const EXCHANGE_STATUSES: readonly ExchangeStatus[] = [
  'REGISTRATION',
  'PLANNING',
  'DRAW_READY',
  'RESOLUTION_PENDING',
  'FINALIZED',
  'COMPLETED',
  'CANCELLED',
  'DISMISSED',
]

export const TERMINAL_STATUSES: readonly ExchangeStatus[] = ['COMPLETED', 'CANCELLED', 'DISMISSED']

export type ParticipationStatus = 'joined' | 'active' | 'withdrawn' | 'removed'
export type Role = 'organizer' | 'participant'

export interface Paged<T> {
  items: T[]
  nextCursor: string | null
}

export interface Budget {
  min: number | null
  max: number | null
  currency: string | null
}

export interface Deadlines {
  registration: string
  planning: string
  drawAutoStartAt: string | null
  exchangeAt: string
}

// ---------------------------------------------------------------- me (§3.1)
export interface Me {
  userId: string
  email: string | null
  displayName: string
  timezone: string
  emailNotifications: boolean
  limits: {
    organizedActive: number
    organizedMax: number
    participatingActive: number
    participatingMax: number
  }
  createdAt: string | null
  updatedAt: string | null
}

export interface PatchMeBody {
  displayName?: string
  timezone?: string
  emailNotifications?: boolean
}

export interface DeleteMeResponse {
  status: 'deletion_scheduled' | 'deleted'
  message?: string
}

export interface MyExchange {
  id: string
  name: string
  status: ExchangeStatus
  phaseLabel: string
  role: Role
  participantId: string | null
  participationStatus: ParticipationStatus | null
  deadlines: Deadlines
  /** `joined` counts everyone holding a spot (joined + active); `active` only the confirmed. */
  counts: { joined: number; active: number }
  budget: Budget
  /** Why a terminal exchange ended (e.g. CANCELLED_BY_ORGANIZER); null while it runs. */
  terminalReason: string | null
}

export interface Notification {
  notificationId: string
  kind: string
  title: string
  body: string
  exchangeId: string | null
  createdAt: string
  read: boolean
}

export interface NotificationPage extends Paged<Notification> {
  unreadCount: number | null
  unreadCountCapped: boolean | null
}

// ---------------------------------------------------------------- exchanges (§3.2)
export interface Schedule {
  registrationDurationHours: number
  planningDurationHours: number
  drawAutoStartHours: number
}

export interface ViewerCan {
  join: boolean
  confirm: boolean
  withdraw: boolean
  editWishlist: boolean
  editRestrictions: boolean
  viewAssignment: boolean
  edit: boolean
  cancel: boolean
  manageParticipants: boolean
  rotateInvite: boolean
  startDraw: boolean
  finalize: boolean
  complete: boolean
}

export interface DrawSummary {
  version: number | null
  requested: boolean
  recalculating: boolean
  locked: boolean
}

export interface ExchangeView {
  id: string
  name: string
  description: string | null
  status: ExchangeStatus
  phaseLabel: string
  organizerName: string | null
  timezone: string | null
  budget: Budget
  schedule: Schedule
  deadlines: Deadlines
  consentWindowHours: number | null
  maxParticipants: number | null
  counts: { joined: number; active: number; withdrawn: number }
  terminalReason: string | null
  version: number
  viewer: {
    isOrganizer: boolean
    participantId: string | null
    participationStatus: ParticipationStatus | null
    can: ViewerCan
  }
  draw: DrawSummary | null
  /** Organizer only, during registration. */
  inviteCode?: string
  inviteUrl?: string
}

export interface CreateExchangeBody {
  name: string
  description?: string
  budgetMin?: number
  budgetMax?: number
  currency: string
  timezone: string
  schedule: {
    registrationDurationHours: number
    planningDurationHours: number
    exchangeAt: string
    drawAutoStartHours?: number
  }
  maxParticipants: number
  consentWindowHours?: number
  organizerParticipates: boolean
}

export interface CreateExchangeResponse {
  id: string
  status: ExchangeStatus
  version: number
  participantId: string | null
  inviteCode: string
  inviteUrl: string
  deadlines: Deadlines
  warnings: string[]
}

export type PatchExchangeBody = Partial<{
  name: string
  description: string
  budgetMin: number
  budgetMax: number
  registrationDurationHours: number
  planningDurationHours: number
  exchangeAt: string
  drawAutoStartHours: number
  consentWindowHours: number
  maxParticipants: number
}>

export interface Participant {
  participantId: string
  displayName: string
  status: ParticipationStatus
  isOrganizer: boolean
  isMe: boolean
}

export interface AuditEntry {
  id: string
  eventType: string
  actorName: string
  metadata: Record<string, unknown>
  createdAt: string
}

// ---------------------------------------------------------------- membership (§3.3)
export type CannotJoinReason = 'ALREADY_MEMBER' | 'REMOVED_BY_ORGANIZER' | 'EXCHANGE_FULL' | 'USER_LIMIT_REACHED'

export interface InvitePreview {
  exchangeId: string
  name: string
  description: string | null
  organizerName: string | null
  budget: Budget
  deadlines: Deadlines
  participantCount: number
  maxParticipants: number
  canJoin: boolean
  cannotJoinReason: CannotJoinReason | null
  participationStatus: ParticipationStatus | null
}

export interface MembershipResult {
  exchangeId: string
  participantId: string
  status: ParticipationStatus
  rejoined?: boolean
}

// ---------------------------------------------------------------- wishlist, assignment (§3.4)
export interface WishItem {
  id?: string
  title: string
  url?: string | null
  estimatedPrice?: number | null
  priority?: number | null
  notes?: string | null
}

export interface Wishlist {
  participantId: string
  note: string | null
  items: WishItem[]
  updatedAt: string | null
}

export type AssignmentState = 'not_ready' | 'recalculating' | 'pending_resolution'

export type Assignment =
  | { status: AssignmentState; message: string }
  | {
      status: 'ok'
      isProvisional: boolean
      drawVersion: number
      recipient: { participantId: string; displayName: string }
      wishlist: { note: string | null; items: WishItem[] }
      budget: Budget
      exchangeAt: string
      purchaseAllowed: boolean
      message: string
    }

export interface GiftPlan {
  idea: string | null
  store: string | null
  link: string | null
  estimatedPrice: number | null
  updatedAt: string | null
}

// ---------------------------------------------------------------- restrictions (§3.5)
export type RestrictionDirection = 'NOT_RECEIVE_FROM' | 'NOT_GIVE_TO'

export interface Restriction {
  restrictionId: string
  direction: RestrictionDirection
  otherParticipantId: string
  otherDisplayName: string | null
  status: string
  createdAt: string
}

// ---------------------------------------------------------------- draw (§3.6)
export interface DrawState {
  exchangeId: string
  exchangeStatus: ExchangeStatus
  state: 'not_started' | 'queued' | 'undetermined' | 'needs_consent' | 'recalculating' | string
  version: number | null
  status: string | null
  createdAt: string | null
  finalizedAt: string | null
  participantCount: number | null
  recalculating: boolean
}

// ---------------------------------------------------------------- resolution (§3.7)
export interface ResolutionSummary {
  status: ExchangeStatus
  cycle: number | null
  round: number | null
  roundStatus: string | null
  optimalSolutionsFound: number | null
  minimumChangesRequired: number | null
  participantsAffected: number | null
  approvals: { accepted: number; declined: number; pending: number; expired: number }
  roundExpiresAt: string | null
  planningDeadline: string
  rejectedRoundsThisCycle: number
  dismissalRisk: string
  lastSolverResult: string | null
}

export interface Proposal {
  proposalId: string
  restriction: { id: string; direction: RestrictionDirection | null; otherDisplayName: string | null }
  message: string
  expiresAt: string
}

// ---------------------------------------------------------------- incidents (§3.8)
export type IncidentType = 'CANT_PARTICIPATE' | 'GIFT_PROBLEM' | 'OTHER'

export interface Incident {
  incidentId: string
  type: IncidentType
  description: string
  status: 'open' | 'acknowledged' | 'resolved'
  organizerNote: string | null
  createdAt: string
  updatedAt: string | null
  /** Organizer only. */
  reporter?: { participantId: string; displayName: string | null }
}
