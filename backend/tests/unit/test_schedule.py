from datetime import UTC, datetime

import pytest

from santa import schedule as sched
from santa.errors import ValidationError

NOW = datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC)  # same as the fixed test clock


def inp(**kw):
    base = dict(created_at=NOW, registration_h=120, planning_h=96,
                exchange_at=datetime(2026, 12, 25, 12, tzinfo=UTC), draw_auto_start_h=24, consent_window_h=24)
    base.update(kw)
    return sched.ScheduleInput(**base)


def test_durations_become_deadlines():
    d = sched.validate(inp(), sched.PROD_RULES)
    assert d == {
        "registrationDeadline": "2026-12-06T10:00:00Z",
        "planningDeadline": "2026-12-10T10:00:00Z",
        "drawAutoStartAt": "2026-12-07T10:00:00Z",
        "exchangeAt": "2026-12-25T12:00:00Z",
    }


@pytest.mark.parametrize("kw,field", [
    ({"registration_h": 23.9}, "schedule.registrationDurationHours"),
    ({"registration_h": 721}, "schedule.registrationDurationHours"),
    ({"planning_h": 47}, "schedule.planningDurationHours"),
    ({"planning_h": 337}, "schedule.planningDurationHours"),
    ({"draw_auto_start_h": 49}, "schedule.drawAutoStartHours"),
    ({"consent_window_h": 0.5}, "consentWindowHours"),
    ({"consent_window_h": 73, "planning_h": 300}, "consentWindowHours"),
    ({"consent_window_h": 49}, "consentWindowHours"),  # more than half of 96 h planning
    ({"exchange_at": datetime(2026, 12, 13, 9, tzinfo=UTC)}, "schedule.exchangeAt"),  # < planning + 72 h
    ({"exchange_at": datetime(2027, 6, 1, tzinfo=UTC)}, "schedule.exchangeAt"),  # > 180 days
])
def test_each_rule_rejects_bad_input(kw, field):
    with pytest.raises(ValidationError) as exc:
        sched.validate(inp(**kw), sched.PROD_RULES)
    assert field in [d["field"] for d in exc.value.details]


def test_boundaries_are_inclusive():
    sched.validate(inp(registration_h=24, planning_h=48, draw_auto_start_h=24, consent_window_h=24,
                       exchange_at=datetime(2026, 12, 7, 10, tzinfo=UTC)), sched.PROD_RULES)


def test_fast_rules_allow_minute_schedules_only_in_dev():
    # dev minimums: 2 min registration, 2 min planning, 3 min purchase
    fast = inp(registration_h=2 / 60, planning_h=2 / 60, draw_auto_start_h=0, consent_window_h=1 / 60,
               exchange_at=datetime(2026, 12, 1, 10, 7, tzinfo=UTC))
    d = sched.validate(fast, sched.FAST_RULES)
    assert d["registrationDeadline"] == "2026-12-01T10:02:00Z"
    assert d["planningDeadline"] == "2026-12-01T10:04:00Z"
    with pytest.raises(ValidationError):
        sched.validate(fast, sched.PROD_RULES)
    with pytest.raises(ValidationError):  # purchase window below 3 min
        sched.validate(inp(registration_h=2 / 60, planning_h=2 / 60, draw_auto_start_h=0, consent_window_h=1 / 60,
                           exchange_at=datetime(2026, 12, 1, 10, 6, tzinfo=UTC)), sched.FAST_RULES)


def test_warnings_for_short_phases():
    assert sched.warnings(inp(), sched.PROD_RULES) == []
    w = sched.warnings(inp(registration_h=48, planning_h=48, draw_auto_start_h=0,
                           exchange_at=datetime(2026, 12, 8, 10, tzinfo=UTC)), sched.PROD_RULES)
    assert len(w) == 3
