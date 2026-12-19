"""Which EventBridge schedules an exchange needs, and the exact messages they send (Phases 3-6)."""

import json

from santa import clock, schedules

# exchangeAt 2026-12-25 12:00 + 48 h completion delay (the default outside dev)
META = {
    "exchangeId": "01EX", "status": "REGISTRATION",
    "registrationDeadline": "2026-12-06T10:00:00Z",
    "drawAutoStartAt": "2026-12-07T10:00:00Z",
    "planningDeadline": "2026-12-10T10:00:00Z",
    "exchangeAt": "2026-12-25T12:00:00Z",
}
PLANNING_CLOSE = ("planning_close", "2026-12-10T10:00:00Z")
COMPLETE = ("complete", "2026-12-27T12:00:00Z")


def test_names_fit_the_64_character_limit():
    ulid = "01KABCDEFGHJKMNPQRSTVWXYZ0"
    for kind in (*schedules.KIND_TO_TYPE, "round-0001-0001-expire", "solver-retry"):
        assert len(schedules.name(ulid, kind)) <= 64
    assert schedules.name("01EX", "registration_close") == "ex-01EX-registration_close"


def deadlines(meta: dict) -> list[tuple[str, str]]:
    """The phase deadlines only (reminders are tested on their own below)."""
    return [(k, at) for k, at in schedules.desired(meta) if not k.startswith("remind-")]


def test_registration_needs_every_future_deadline():
    assert deadlines(META) == [("registration_close", "2026-12-06T10:00:00Z"),
                                       ("draw_autostart", "2026-12-07T10:00:00Z"), PLANNING_CLOSE, COMPLETE]


def test_zero_hour_autostart_is_handled_by_registration_close():
    meta = {**META, "drawAutoStartAt": META["registrationDeadline"]}
    assert deadlines(meta) == [("registration_close", "2026-12-06T10:00:00Z"), PLANNING_CLOSE, COMPLETE]


def test_planning_needs_autostart_only_until_a_draw_is_requested():
    planning = {**META, "status": "PLANNING"}
    assert deadlines(planning) == [("draw_autostart", "2026-12-07T10:00:00Z"), PLANNING_CLOSE, COMPLETE]
    assert deadlines({**planning, "drawRequestedAt": "2026-12-06T11:00:00Z"}) == [PLANNING_CLOSE, COMPLETE]


def test_later_statuses():
    for status in ("DRAW_READY", "RESOLUTION_PENDING"):
        assert deadlines({**META, "status": status, "drawRequestedAt": "x"}) == [PLANNING_CLOSE, COMPLETE]
    assert deadlines({**META, "status": "FINALIZED", "drawRequestedAt": "x"}) == [COMPLETE]
    for status in ("CANCELLED", "DISMISSED", "COMPLETED"):
        assert schedules.desired({**META, "status": status}) == []


def test_deadline_message_is_canonical():
    body = schedules.deadline_message("01EX", "registration_close", "2026-12-06T10:00:00Z")
    assert json.loads(body) == {"type": "REGISTRATION_DEADLINE", "exchangeId": "01EX",
                                "kind": "registration_close", "deadline": "2026-12-06T10:00:00Z"}
    # identical for the schedule and the sweep, so content-based deduplication matches them
    assert body == schedules.deadline_message("01EX", "registration_close", "2026-12-06T10:00:00Z")
    assert " " not in body


# ---------------------------------------------------------------- reminders (Phase 6, design §5.4)
def reminders(meta: dict) -> dict[str, str]:
    return {k: at for k, at in schedules.desired(meta) if k.startswith("remind-")}


def test_reminders_point_before_each_deadline():  # prod offsets: 24 h / 6 h / 24 h / 48 h
    assert reminders(META) == {
        "remind-registration": "2026-12-05T10:00:00Z",
        "remind-draw": "2026-12-07T04:00:00Z",
        "remind-finalize": "2026-12-09T10:00:00Z",
        "remind-exchange": "2026-12-23T12:00:00Z",
    }


def test_reminders_follow_the_status_and_the_draw():
    planning = {**META, "status": "PLANNING"}
    assert set(reminders(planning)) == {"remind-draw", "remind-finalize", "remind-exchange"}
    assert "remind-draw" not in reminders({**planning, "drawRequestedAt": "x"})
    assert "remind-draw" not in reminders({**META, "drawAutoStartAt": META["registrationDeadline"]})
    assert set(reminders({**META, "status": "FINALIZED"})) == {"remind-exchange"}
    assert reminders({**META, "status": "CANCELLED"}) == {}


def test_a_reminder_whose_time_passed_is_not_sent_late():
    clock.set_now(clock.parse("2026-12-05T12:00:00Z"))  # after registration - 24 h
    assert "remind-registration" not in reminders(META)
    assert schedules.kind_type("remind-consent-0001-0002") == "REMINDER"
    assert schedules.kind_type("remind-exchange") == "REMINDER"
