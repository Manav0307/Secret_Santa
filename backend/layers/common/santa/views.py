"""Read models shared by API functions: phase labels, exchange summaries, viewer permissions."""

from santa import clock
from santa import state_machine as sm

PHASE_LABELS = {
    sm.REGISTRATION: "Registration",
    sm.PLANNING: "Planning",
    sm.DRAW_READY: "Planning",
    sm.RESOLUTION_PENDING: "Planning",
    sm.FINALIZED: "Purchase",
    sm.DISMISSED: "Dismissed",
    sm.COMPLETED: "Completed",
    sm.CANCELLED: "Cancelled",
}
WISHLIST_EDIT_STATUSES = (sm.REGISTRATION, sm.PLANNING, sm.DRAW_READY, sm.RESOLUTION_PENDING, sm.FINALIZED)
PLANNING_STATUSES = (sm.PLANNING, sm.DRAW_READY, sm.RESOLUTION_PENDING)
COUNTED = ("joined", "active")  # participant statuses that count toward limits


def registration_open(meta: dict) -> bool:
    return meta.get("status") == sm.REGISTRATION and meta["registrationDeadline"] > clock.now_iso()


def deadlines(meta: dict) -> dict:
    return {
        "registration": meta["registrationDeadline"],
        "planning": meta["planningDeadline"],
        "drawAutoStartAt": meta.get("drawAutoStartAt"),
        "exchangeAt": meta["exchangeAt"],
    }


def budget(meta: dict) -> dict:
    return {"min": meta.get("budgetMin"), "max": meta.get("budgetMax"), "currency": meta.get("currency")}


def summary(meta: dict) -> dict:
    """Fields any member may see."""
    return {
        "id": meta["exchangeId"],
        "name": meta["name"],
        "description": meta.get("description"),
        "status": meta["status"],
        "phaseLabel": PHASE_LABELS.get(meta["status"], meta["status"]),
        "organizerName": meta.get("organizerName"),
        "timezone": meta.get("timezone"),
        "budget": budget(meta),
        "schedule": {
            "registrationDurationHours": meta["registrationDurationHours"],
            "planningDurationHours": meta["planningDurationHours"],
            "drawAutoStartHours": meta["drawAutoStartHours"],
        },
        "deadlines": deadlines(meta),
        "consentWindowHours": meta.get("consentWindowHours"),
        "maxParticipants": meta.get("maxParticipants"),
        "counts": {
            "joined": meta.get("joinedCount", 0),
            "active": meta.get("activeCount", 0),
            "withdrawn": meta.get("withdrawnCount", 0),
        },
        "terminalReason": meta.get("terminalReason"),
        "version": meta["version"],
    }


def viewer_can(meta: dict, is_organizer: bool, part_status: str | None) -> dict:
    status = meta["status"]
    reg_open = registration_open(meta)
    counted = part_status in COUNTED
    non_terminal = status not in sm.TERMINAL
    return {
        "join": reg_open and part_status in (None, "withdrawn"),
        "confirm": reg_open and part_status == "joined",
        "withdraw": (reg_open and counted) or (
            part_status == "active" and status in PLANNING_STATUSES and meta["planningDeadline"] > clock.now_iso()),
        "editWishlist": counted and status in WISHLIST_EDIT_STATUSES,
        "editRestrictions": reg_open and counted,
        "viewAssignment": part_status == "active" and status in (sm.DRAW_READY, sm.FINALIZED, sm.COMPLETED),
        "edit": is_organizer and non_terminal,
        "cancel": is_organizer and non_terminal,
        "manageParticipants": is_organizer and reg_open,
        "rotateInvite": is_organizer and reg_open,
        "startDraw": is_organizer and status == sm.PLANNING and not meta.get("drawRequestedAt"),
        "finalize": is_organizer and status == sm.DRAW_READY and not meta.get("drawStale"),
        "complete": is_organizer and status == sm.FINALIZED and meta["exchangeAt"] <= clock.now_iso(),
    }


def draw_summary(meta: dict) -> dict | None:
    """What any member may know about the draw: never the mapping."""
    version = int(meta.get("currentDrawVersion") or 0)
    if not version and not meta.get("drawRequestedAt"):
        return None
    return {
        "version": version or None,
        "requested": bool(meta.get("drawRequestedAt")),
        "recalculating": bool(meta.get("drawStale")) and bool(version),
        "locked": meta["status"] in (sm.FINALIZED, sm.COMPLETED),
    }
