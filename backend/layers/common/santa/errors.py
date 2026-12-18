"""Domain errors and their HTTP mapping (design §3 conventions).

Error body shape: {"error": {"code": "...", "message": "...", "details": {...}}}
"""


class SantaError(Exception):
    status = 500
    code = "INTERNAL"
    default_message = "Something went wrong."

    def __init__(self, message: str | None = None, details: dict | list | None = None):
        self.message = message or self.default_message
        self.details = details or {}
        super().__init__(self.message)

    def body(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "details": self.details}}


class ValidationError(SantaError):
    status, code, default_message = 400, "VALIDATION_ERROR", "The request is invalid."


class Unauthenticated(SantaError):
    status, code, default_message = 401, "UNAUTHENTICATED", "Sign in required."


class Forbidden(SantaError):
    status, code, default_message = 403, "FORBIDDEN", "You can't do this."


class RemovedByOrganizer(SantaError):
    status, code, default_message = 403, "REMOVED_BY_ORGANIZER", "The organizer removed you from this exchange."


class NotFound(SantaError):
    status, code, default_message = 404, "NOT_FOUND", "Not found."


class InvalidPhase(SantaError):
    status, code, default_message = 409, "INVALID_PHASE", "Not allowed in the exchange's current phase."


class VersionConflict(SantaError):
    status, code, default_message = 409, "VERSION_CONFLICT", "The exchange changed. Reload and try again."


class AlreadyMember(SantaError):
    status, code, default_message = 409, "ALREADY_MEMBER", "You're already in this exchange."


class AlreadyExists(SantaError):
    status, code, default_message = 409, "ALREADY_EXISTS", "This already exists."


class DrawInProgress(SantaError):
    status, code, default_message = 409, "DRAW_IN_PROGRESS", "A draw is already in progress."


class DrawInvalid(SantaError):
    status, code, default_message = 409, "DRAW_INVALID", "The draw is out of date and is being recalculated."


class RestrictionLimit(SantaError):
    status, code, default_message = 409, "RESTRICTION_LIMIT", "You can have at most 3 restrictions."


class DeadlinePassed(SantaError):
    status, code, default_message = 409, "DEADLINE_PASSED", "This deadline has already passed."


class AccountInUse(SantaError):
    status, code, default_message = 409, "ACCOUNT_IN_USE", "Your account is still needed by an exchange."


class UserLimitReached(SantaError):
    status, code, default_message = 409, "USER_LIMIT_REACHED", "You've reached the limit for active exchanges."


class ExchangeFull(SantaError):
    status, code, default_message = 409, "EXCHANGE_FULL", "This exchange has reached its participant limit."


class InviteExpired(SantaError):
    status, code, default_message = 410, "INVITE_EXPIRED", "This invite link is no longer valid."


class RateLimited(SantaError):
    status, code, default_message = 429, "RATE_LIMITED", "Too many requests. Try again shortly."
