"""Phase 7: account deletion (design §3.1; test plan §9.14) and the 90-day purge (§5.4; §9.12)."""

from datetime import timedelta

from santa import clock, db, keys, notify
from santa import state_machine as sm
from tests.backbone import (
    ENGINE,
    SCHEDULER,
    at,
    fire,
    pump,
    receive_all,
    route_user_events,
    run_engine,
    setup_exchange,
)
from tests.conftest import FakeContext
from tests.helpers import EXCHANGES, ME, WISHLIST, Api, items, meta, profile

DRAW = Api("api_draw")
REG_CLOSE, COMPLETE_AT = "2026-12-06T10:00:00Z", "2026-12-27T12:00:00Z"


def delete_me(bb, uid: str):
    s, body, _ = ME.call("DELETE", "/me", uid)
    if s == 202:
        route_user_events(bb, uid)
    return s, body


def pid_of(ex_id: str, uid: str) -> str:
    return db.get(keys.ex_pk(ex_id), keys.member_sk(uid))["participantId"]


def drawn(bb, n: int = 5) -> dict:
    ex = setup_exchange(bb, active=n)
    at(REG_CLOSE)
    fire(bb, ex["id"], "registration_close")
    DRAW.call("POST", f"/exchanges/{ex['id']}/draw", "org")
    pump(bb, ex["id"])
    assert meta(ex["id"])["status"] == sm.DRAW_READY
    return ex


# ---------------------------------------------------------------- blocked
def test_blocked_while_organizing_a_running_exchange(bb):
    ex = setup_exchange(bb, active=1)
    s, body = delete_me(bb, "org")
    assert s == 409 and body["error"]["code"] == "ACCOUNT_IN_USE"
    assert EXCHANGES.call("POST", f"/exchanges/{ex['id']}/cancel", "org", {})[0] == 200
    pump(bb, ex["id"])
    assert delete_me(bb, "org")[0] == 202
    assert bb.cognito.deleted == ["org"]


def test_blocked_while_in_a_finalized_exchange(bb):
    ex = drawn(bb, 4)
    DRAW.call("POST", f"/exchanges/{ex['id']}/finalize", "org")
    pump(bb, ex["id"])
    s, body = delete_me(bb, "a0")
    assert s == 409 and body["error"]["code"] == "ACCOUNT_IN_USE"
    assert profile("a0") and bb.cognito.deleted == []


# ---------------------------------------------------------------- registration
def test_deletion_during_registration_withdraws_and_erases(bb):
    ex = setup_exchange(bb, active=3)
    x, pid = ex["id"], pid_of(ex["id"], "a0")
    WISHLIST.call("PUT", f"/exchanges/{x}/wishlist", "a0", {"note": "socks", "items": []})
    notify.send(["a0"], "draw_ready", meta(x))
    before = meta(x)
    s, body = delete_me(bb, "a0")
    assert s == 202 and body["status"] == "deletion_scheduled"

    part = db.get(keys.ex_pk(x), keys.part_sk(pid))
    assert part["status"] == "withdrawn" and part["displayName"] == "Deleted user"
    assert part["userId"].startswith("sha256:") and "GSI1PK" not in part
    m = meta(x)
    assert (m["activeCount"], m["joinedCount"]) == (before["activeCount"] - 1, before["joinedCount"] - 1)
    assert db.get(keys.ex_pk(x), keys.wish_sk(pid)) is None
    assert db.get(keys.ex_pk(x), keys.member_sk("a0")) is None
    assert db.query_prefix(keys.user_pk("a0"), "NOTIF#", consistent=True)[0] == []
    assert all(a.get("actorUserId") != "a0" for a in items(x, "AUDIT#"))
    tomb = profile("a0")
    assert tomb["deletedAt"] and "email" not in tomb and "displayName" not in tomb
    assert bb.cognito.deleted == ["a0"]
    assert ME.call("GET", "/me", "a0")[0] == 403  # a token still in use can't bring the profile back


def test_nothing_new_can_start_while_a_deletion_is_pending(bb):
    ex = setup_exchange(bb, active=2)
    before = meta(ex["id"])["activeCount"]
    s, _, _ = ME.call("DELETE", "/me", "a0")  # requested, engine not run yet
    assert s == 202
    assert ME.call("DELETE", "/me", "a0")[0] == 202  # a repeat is harmless
    assert ME.call("GET", "/me", "a0")[0] == 403
    s, _, _ = EXCHANGES.call("POST", "/exchanges", "a0", {
        "name": "x", "budgetMin": 1, "budgetMax": 2, "currency": "INR", "timezone": "UTC", "maxParticipants": 5,
        "schedule": {"registrationDurationHours": 48, "planningDurationHours": 48,
                     "exchangeAt": "2026-12-30T12:00:00Z"}})
    assert s == 403
    route_user_events(bb, "a0")
    assert bb.cognito.deleted == ["a0"] and meta(ex["id"])["activeCount"] == before - 1


# ---------------------------------------------------------------- planning: redraw
def test_deletion_during_planning_redraws_for_everyone_else(bb):
    ex = drawn(bb, 5)
    x, gone = ex["id"], pid_of(ex["id"], "a1")
    WISHLIST.call("PUT", f"/exchanges/{x}/gift-plan", "a1", {"idea": "book"})
    assert delete_me(bb, "a1")[0] == 202
    pump(bb, x)  # PARTICIPANT_WITHDREW -> minimum-change redraw
    m = meta(x)
    assert m["status"] == sm.DRAW_READY and m["currentDrawVersion"] == 2 and not m.get("drawStale")
    actives = [p["participantId"] for p in items(x, "PART#") if p["status"] == "active"]
    assert gone not in actives and len(actives) == 4
    mapping = {g: db.get(keys.assign_pk(x, g), keys.draw_sk(2))["recipientPid"] for g in actives}
    assert sorted(mapping.values()) == sorted(actives) and all(g != r for g, r in mapping.items())
    assert db.query_prefix(keys.assign_pk(x, gone), "PLAN#", consistent=True)[0] == []


# ---------------------------------------------------------------- history + idempotency
def test_ended_exchanges_keep_an_anonymous_row_and_a_repeat_is_harmless(bb):
    ex = drawn(bb, 4)
    x, pid = ex["id"], pid_of(ex["id"], "a2")
    DRAW.call("POST", f"/exchanges/{x}/finalize", "org")
    pump(bb, x)
    at(COMPLETE_AT)
    fire(bb, x, "complete")
    assert meta(x)["status"] == sm.COMPLETED
    assert delete_me(bb, "a2")[0] == 202
    part = db.get(keys.ex_pk(x), keys.part_sk(pid))
    assert part["status"] == "active" and part["displayName"] == "Deleted user"  # history, not the person
    # the same message again (redelivery): only the login check runs, nothing breaks
    import json
    ENGINE.handler({"Records": [{"body": json.dumps({"type": "ACCOUNT_DELETION", "userId": "a2"})}]},
                   FakeContext())
    assert bb.cognito.deleted == ["a2"]


# ---------------------------------------------------------------- purge (§5.4)
def test_purge_removes_everything_90_days_after_the_end(bb):
    ex = drawn(bb, 4)
    x = ex["id"]
    WISHLIST.call("PUT", f"/exchanges/{x}/gift-plan", "a0", {"idea": "scarf"})
    assert EXCHANGES.call("POST", f"/exchanges/{x}/cancel", "org", {})[0] == 200
    pump(bb, x)
    m = meta(x)
    pids = [p["participantId"] for p in items(x, "PART#")]
    code = m["inviteCode"]

    clock.set_now(clock.parse(m["purgeAt"]) - timedelta(days=1))  # not due yet
    SCHEDULER.handler({"job": "daily"}, FakeContext())
    run_engine([b["Body"] for b in receive_all(bb, bb.engine_url)])
    assert meta(x) is not None

    clock.set_now(clock.parse(m["purgeAt"]) + timedelta(hours=1))
    assert SCHEDULER.handler({"job": "daily"}, FakeContext())["purgesQueued"] == 1
    run_engine([b["Body"] for b in receive_all(bb, bb.engine_url)])
    assert db.query_prefix(keys.ex_pk(x), "", consistent=True)[0] == []
    for p in pids:
        assert db.query_prefix(keys.assign_pk(x, p), "", consistent=True)[0] == []
    assert db.get(keys.invite_pk(code), keys.INVITE) is None
    assert SCHEDULER.handler({"job": "daily"}, FakeContext())["purgesQueued"] == 0
