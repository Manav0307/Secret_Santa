/** Error codes the backend returns in `{ "error": { "code", "message", "details" } }` (design §3). */
export type ApiErrorCode =
  | 'VALIDATION_ERROR'
  | 'UNAUTHENTICATED'
  | 'FORBIDDEN'
  | 'REMOVED_BY_ORGANIZER'
  | 'NOT_FOUND'
  | 'INVALID_PHASE'
  | 'VERSION_CONFLICT'
  | 'ALREADY_MEMBER'
  | 'ALREADY_EXISTS'
  | 'DRAW_IN_PROGRESS'
  | 'DRAW_INVALID'
  | 'RESTRICTION_LIMIT'
  | 'DEADLINE_PASSED'
  | 'ACCOUNT_IN_USE'
  | 'USER_LIMIT_REACHED'
  | 'EXCHANGE_FULL'
  | 'INVITE_EXPIRED'
  | 'RATE_LIMITED'
  | 'INTERNAL'
  // client-side only
  | 'NETWORK_ERROR'
  | 'UNKNOWN'

export interface FieldError {
  field?: string
  message: string
}

export class ApiError extends Error {
  readonly status: number
  readonly code: ApiErrorCode
  readonly details: unknown

  constructor(status: number, code: ApiErrorCode, message: string, details?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.details = details
  }

  /** Per-field messages from a VALIDATION_ERROR (`details: [{field, message}]`). */
  get fieldErrors(): FieldError[] {
    if (!Array.isArray(this.details)) return []
    return this.details.filter(
      (d): d is FieldError => typeof d === 'object' && d !== null && typeof d.message === 'string',
    )
  }
}

export function isApiError(error: unknown, code?: ApiErrorCode): error is ApiError {
  return error instanceof ApiError && (code === undefined || error.code === code)
}

const FALLBACK: Partial<Record<ApiErrorCode, string>> = {
  VALIDATION_ERROR: 'Some details are not valid. Please check the form.',
  FORBIDDEN: "You don't have permission to do that.",
  REMOVED_BY_ORGANIZER: 'The organizer removed you from this exchange.',
  NOT_FOUND: "We couldn't find that. It may have been removed, or you may not be a member.",
  INVALID_PHASE: "That isn't possible in the exchange's current phase.",
  ALREADY_MEMBER: "You're already a member of this exchange.",
  ALREADY_EXISTS: 'That already exists.',
  DRAW_IN_PROGRESS: 'The draw is running. Please wait a moment.',
  DRAW_INVALID: 'The draw needs to be recalculated. Please try again shortly.',
  RESTRICTION_LIMIT: 'You can have at most 3 restrictions.',
  DEADLINE_PASSED: 'That deadline has already passed.',
  ACCOUNT_IN_USE: "Your account can't be deleted right now.",
  USER_LIMIT_REACHED: "You've reached your limit of active exchanges.",
  EXCHANGE_FULL: 'This exchange is full.',
  INVITE_EXPIRED: 'This invitation link is no longer valid.',
}

/** Text to show the user for any error thrown by the API layer (or anything else). */
export function friendlyMessage(error: unknown): string {
  if (!(error instanceof ApiError)) return 'Something went wrong. Please try again.'
  switch (error.code) {
    case 'NETWORK_ERROR':
      return "Can't reach the server. Check your connection and try again."
    case 'RATE_LIMITED':
      return 'Too many requests. Please wait a moment and try again.'
    case 'UNAUTHENTICATED':
      return 'Your session has ended. Please sign in again.'
    case 'VERSION_CONFLICT':
      return 'Someone else changed this exchange. The latest version has been loaded; please try again.'
    case 'INTERNAL':
    case 'UNKNOWN':
      return 'Something went wrong on our side. Please try again.'
    default:
      // The backend's messages are written for users, so prefer them.
      return error.message || FALLBACK[error.code] || 'Something went wrong. Please try again.'
  }
}

/** Builds an ApiError from a failed response (backend error shape, or API Gateway's own bodies). */
export function toApiError(status: number, body: unknown): ApiError {
  const err = (body as { error?: { code?: string; message?: string; details?: unknown } } | null)?.error
  if (err?.code) {
    return new ApiError(status, err.code as ApiErrorCode, err.message ?? '', err.details)
  }
  // API Gateway answers some requests itself: {"message": "..."}
  const gatewayMessage = (body as { message?: string } | null)?.message ?? ''
  if (status === 401) return new ApiError(401, 'UNAUTHENTICATED', gatewayMessage)
  if (status === 403) return new ApiError(403, 'FORBIDDEN', '')
  if (status === 404) return new ApiError(404, 'NOT_FOUND', '')
  if (status === 429) return new ApiError(429, 'RATE_LIMITED', gatewayMessage)
  if (status >= 500) return new ApiError(status, 'INTERNAL', '')
  return new ApiError(status, 'UNKNOWN', gatewayMessage)
}
