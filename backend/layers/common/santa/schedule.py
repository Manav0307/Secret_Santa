"""Exchange schedule rules: durations -> deadlines, and validation (design §3.2).

Phase 1 (registration): createdAt -> registrationDeadline = createdAt + registrationDurationHours
Phase 2 (planning):     -> planningDeadline = registrationDeadline + planningDurationHours
Phase 3 (purchase):     -> exchangeAt (chosen by the organizer)
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from santa import clock, config
from santa.errors import ValidationError


@dataclass(frozen=True)
class Rules:
    reg_min_h: float
    plan_min_h: float
    purchase_min_h: float
    consent_min_h: float
    reg_edit_margin_h: float        # a new registrationDeadline must be >= now + this
    plan_edit_margin_h: float       # in Phase 2, a new planningDeadline must be >= now + this
    finalized_exchange_margin_h: float  # in Phase 3, a new exchangeAt must be >= now + this
    reg_max_h: float = 30 * 24
    plan_max_h: float = 14 * 24
    consent_max_h: float = 72
    exchange_max_days: int = 180
    min_participants: int = 3
    max_participants: int = 200
    recommended_reg_h: float = 5 * 24
    recommended_plan_h: float = 4 * 24
    recommended_purchase_h: float = 5 * 24


PROD_RULES = Rules(reg_min_h=24, plan_min_h=48, purchase_min_h=72, consent_min_h=1,
                   reg_edit_margin_h=1, plan_edit_margin_h=24, finalized_exchange_margin_h=24)
# dev only: 2 min registration, 2 min planning, 3 min purchase (correction C7, values chosen by Manav)
FAST_RULES = Rules(reg_min_h=2 / 60, plan_min_h=2 / 60, purchase_min_h=3 / 60, consent_min_h=1 / 60,
                   reg_edit_margin_h=1 / 60, plan_edit_margin_h=1 / 60, finalized_exchange_margin_h=1 / 60)


def rules() -> Rules:
    return FAST_RULES if config.FAST_SCHEDULES else PROD_RULES


def hours(h: float) -> timedelta:
    return timedelta(seconds=round(float(h) * 3600))


def _fmt(h: float) -> str:
    if h >= 1:
        return f"{h:g} h"
    return f"{round(h * 60):g} min"


@dataclass
class ScheduleInput:
    created_at: datetime
    registration_h: float
    planning_h: float
    exchange_at: datetime
    draw_auto_start_h: float
    consent_window_h: float


def deadlines(s: ScheduleInput) -> dict[str, str]:
    reg = s.created_at + hours(s.registration_h)
    plan = reg + hours(s.planning_h)
    return {
        "registrationDeadline": clock.iso(reg),
        "planningDeadline": clock.iso(plan),
        "drawAutoStartAt": clock.iso(reg + hours(s.draw_auto_start_h)),
        "exchangeAt": clock.iso(s.exchange_at),
    }


def validate(s: ScheduleInput, r: Rules | None = None) -> dict[str, str]:
    """Check every rule from the §3.2 validation table. Returns the computed deadlines.

    Raises ValidationError listing every failing field.
    """
    r = r or rules()
    errors: list[dict] = []

    def bad(field: str, message: str) -> None:
        errors.append({"field": field, "message": message})

    if not r.reg_min_h <= s.registration_h <= r.reg_max_h:
        bad("schedule.registrationDurationHours", f"must be between {_fmt(r.reg_min_h)} and {_fmt(r.reg_max_h)}")
    if not r.plan_min_h <= s.planning_h <= r.plan_max_h:
        bad("schedule.planningDurationHours", f"must be between {_fmt(r.plan_min_h)} and {_fmt(r.plan_max_h)}")
    if not 0 <= s.draw_auto_start_h <= s.planning_h / 2:
        bad("schedule.drawAutoStartHours", "must be between 0 and half of planningDurationHours")
    if not (r.consent_min_h <= s.consent_window_h <= r.consent_max_h and s.consent_window_h <= s.planning_h / 2):
        bad("consentWindowHours",
            f"must be between {_fmt(r.consent_min_h)} and {_fmt(r.consent_max_h)}, "
            "and at most half of planningDurationHours")

    d = deadlines(s)
    plan_deadline = clock.parse(d["planningDeadline"])
    if s.exchange_at < plan_deadline + hours(r.purchase_min_h):
        bad("schedule.exchangeAt",
            f"must be at least {_fmt(r.purchase_min_h)} after the planning deadline ({d['planningDeadline']})")
    if s.exchange_at > clock.now() + timedelta(days=r.exchange_max_days):
        bad("schedule.exchangeAt", f"must be at most {r.exchange_max_days} days from now")

    if errors:
        raise ValidationError("The schedule is invalid.", details=errors)
    return d


def warnings(s: ScheduleInput, r: Rules | None = None) -> list[str]:
    r = r or rules()
    out = []
    purchase_h = (s.exchange_at - clock.parse(deadlines(s)["planningDeadline"])).total_seconds() / 3600
    if s.registration_h < r.recommended_reg_h:
        out.append(f"Registration is shorter than the recommended {_fmt(r.recommended_reg_h)}.")
    if s.planning_h < r.recommended_plan_h:
        out.append(f"Planning is shorter than the recommended {_fmt(r.recommended_plan_h)}.")
    if purchase_h < r.recommended_purchase_h:
        out.append(f"The purchase window is shorter than the recommended {_fmt(r.recommended_purchase_h)}.")
    return out
