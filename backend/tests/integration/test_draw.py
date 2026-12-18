"""Phase 4: the draw end to end (design §3.3, §3.4, §3.6, §5.1, §7.5; test plan §9.1-9.6)."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from santa import db, draws, keys
from santa import state_machine as sm
from santa.errors import VersionConflict
from tests.backbone import SCHEDULER, at, fire, pump, run_engine, setup_exchange
from tests.conftest import FakeContext
from tests.helpers import EXCHANGES, MEMBERSHIP, RESTRICTIONS, WISHLIST, Api, items, meta, profile

DRAW = Api("api_draw")
REG_CLOSE, AUTOSTART = "2026-12-06T10:00:00Z", "2026-12-07T10:00:00Z"
PLANNING_DEADLINE, EXCHANGE_AT, COMPLETE_AT = "2026-12-10T10:00:00Z", "2026-12-25T12:00:00Z", "2026-12-27T12:00:00Z"


# ---------------------------------------------------------------- helpers
def users_of(ex_id: str) -> dict[str, str]:
    """userId -> participantId for active participants."""
    return {p["userId"]: p["participantId"] for p in items(ex_id, "PART#") if p["status"] == "active"}


def to_planning(bb, n: int, **overrides) -> dict:
    ex = setup_exchange(bb, active=n, **overrides)
    at(REG_CLOSE)
    fire(bb, ex["id"], "registration_close")
    assert meta(ex["id"])["status"] == sm.PLANNING
    return ex


def drawn(bb, n: int, **overrides) -> dict:
    ex = to_planning(bb, n, **overrides)
    s, body, _ = DRAW.call("POST", f"/exchanges/{ex['id']}/draw", "org")
    assert s == 202 and body == {"status": "queued"}, body
    pump(bb, ex["id"])
    assert meta(ex["id"])["status"] == sm.DRAW_READY
    return ex


def my_assignment(ex_id: str, uid: str):
    return WISHLIST.call("GET", f"/exchanges/{ex_id}/my-assignment", uid)


def mapping(ex_id: str) -> dict[str, str]:
    """giver pid -> recipient pid, as each user sees it through my-assignment."""
    out = {}
    for uid, pid in users_of(ex_id).items():
        s, body, _ = my_assignment(ex_id, uid)
        assert s == 200 and body["status"] == "ok", body
        out[pid] = body["recipient"]["participantId"]
    return out


def assert_perfect(m: dict[str, str], pids) -> None:
    assert set(m) == set(pids) and sorted(m.values()) == sorted(pids)
    assert all(g != r for g, r in m.items())


def withdraw(ex_id: str, uid: str):
    return MEMBERSHIP.call("POST", f"/exchanges/{ex_id}/withdraw", uid, {})


# ---------------------------------------------------------------- draw + my-assignment
def test_full_draw_gives_everyone_exactly_their_own_recipient(bb):
    ex = drawn(bb, 6)
    m = meta(ex["id"])
    assert (m["currentDrawVersion"], m["nextDrawVersion"], m["drawStale"]) == (1, 2, False)
    assert m["GSI2SK"] == f"{PLANNING_DEADLINE}#{ex['id']}"
    result = mapping(ex["id"])
    assert_perfect(result, users_of(ex["id"]).values())

    s, body, _ = my_assignment(ex["id"], "a0")
    assert body["isProvisional"] is True and body["purchaseAllowed"] is False
    assert "Do not buy yet" in body["message"] and body["budget"]["currency"] == "INR"
    # notifications: everyone told, nobody's recipient named
    for uid in users_of(ex["id"]):
        notes = db.query_prefix(keys.user_pk(uid), "NOTIF#")[0]
        assert [n["kind"] for n in notes] == ["assignment_ready"]
        assert all(p not in json.dumps(notes, default=str) for p in users_of(ex["id"]).values())
    assert bb.solver.calls == 1


def test_recipient_sees_the_wishlist_of_their_recipient_only(bb):
    ex = to_planning(bb, 3)
    for uid in ("org", "a0", "a1"):
        WISHLIST.call("PUT", f"/exchanges/{ex['id']}/wishlist", uid, {"note": f"note of {uid}", "items": []})
    DRAW.call("POST", f"/exchanges/{ex['id']}/draw", "org")
    pump(bb, ex["id"])
    pid_to_uid = {p: u for u, p in users_of(ex["id"]).items()}
    for uid in ("org", "a0", "a1"):
        _, body, _ = my_assignment(ex["id"], uid)
        assert body["wishlist"]["note"] == f"note of {pid_to_uid[body['recipient']['participantId']]}"


def test_no_route_exposes_the_mapping(bb):
    ex = drawn(bb, 4)
    pids = set(users_of(ex["id"]).values())
    s, draw_view, _ = DRAW.call("GET", f"/exchanges/{ex['id']}/draw", "org")
    assert s == 200 and draw_view["state"] == "provisional" and draw_view["participantCount"] == 4
    responses = [
        draw_view,
        EXCHANGES.call("GET", f"/exchanges/{ex['id']}", "org")[1],
        EXCHANGES.call("GET", f"/exchanges/{ex['id']}/participants", "org")[1],
        EXCHANGES.call("GET", f"/exchanges/{ex['id']}/audit", "org")[1],
    ]
    for body in responses:
        text = json.dumps(body)
        assert "recipient" not in text.lower() and "assignments" not in text.lower()
    # the organizer's own my-assignment shows only the organizer's own recipient
    _, mine, _ = my_assignment(ex["id"], "org")
    assert set(mine) >= {"recipient"} and json.dumps(mine).count("participantId") == 1
    assert mine["recipient"]["participantId"] in pids


def test_draw_endpoints_are_organizer_only_and_planning_only(bb):
    ex = setup_exchange(bb, active=3)
    assert DRAW.call("POST", f"/exchanges/{ex['id']}/draw", "org")[1]["error"]["code"] == "INVALID_PHASE"
    at(REG_CLOSE)
    fire(bb, ex["id"], "registration_close")
    assert DRAW.call("POST", f"/exchanges/{ex['id']}/draw", "a0")[0] == 403
    assert DRAW.call("GET", f"/exchanges/{ex['id']}/draw", "a0")[0] == 403
    assert DRAW.call("GET", f"/exchanges/{ex['id']}/draw", "stranger")[0] == 404
    assert DRAW.call("POST", f"/exchanges/{ex['id']}/draw", "org")[0] == 202
    s, body, _ = DRAW.call("POST", f"/exchanges/{ex['id']}/draw", "org")
    assert s == 409 and body["error"]["code"] == "INVALID_PHASE"
    assert DRAW.call("GET", f"/exchanges/{ex['id']}/draw", "org")[1]["state"] == "queued"
    assert my_assignment(ex["id"], "a0")[1]["status"] == "not_ready"


def test_my_assignment_is_scoped_to_the_caller(bb):
    ex = drawn(bb, 4)
    # a stranger, and a different exchange id in the path, reveal nothing
    assert my_assignment(ex["id"], "stranger")[0] == 404
    assert my_assignment("01NOTANEXCHANGE0000000000", "a0")[0] == 404
    assert my_assignment("EX#" + ex["id"], "a0")[0] == 404
    # query strings or bodies can't redirect the lookup to someone else
    pids = users_of(ex["id"])
    s1, mine, _ = my_assignment(ex["id"], "a0")
    s2, again, _ = WISHLIST.call("GET", f"/exchanges/{ex['id']}/my-assignment", "a0",
                                 query={"participantId": pids["a1"]})
    assert mine == again


def test_auto_start_runs_the_draw(bb):
    ex = to_planning(bb, 3)
    at(AUTOSTART)
    fire(bb, ex["id"], "draw_autostart")
    m = meta(ex["id"])
    assert m["status"] == sm.DRAW_READY and m["drawRequestedBy"] == "auto"


# ---------------------------------------------------------------- infeasible (correction C9)
def test_infeasible_draw_is_recorded_and_dismissed_at_the_deadline(bb):
    ex = setup_exchange(bb, active=3)
    pids = users_of(ex["id"])
    for other in ("a0", "a1"):  # org refuses to give to both others: org has no possible recipient
        s, body, _ = RESTRICTIONS.call("POST", f"/exchanges/{ex['id']}/restrictions", "org",
                                       {"otherParticipantId": pids[other], "direction": "NOT_GIVE_TO"})
        assert s == 201, body
    at(REG_CLOSE)
    fire(bb, ex["id"], "registration_close")
    DRAW.call("POST", f"/exchanges/{ex['id']}/draw", "org")
    pump(bb, ex["id"])
    m = meta(ex["id"])
    assert m["status"] == sm.PLANNING and m["lastDrawOutcome"] == "INFEASIBLE"
    assert DRAW.call("GET", f"/exchanges/{ex['id']}/draw", "org")[1]["state"] == "infeasible"
    assert "DRAW_INFEASIBLE" in [a["eventType"] for a in items(ex["id"], "AUDIT#")]
    at(PLANNING_DEADLINE)
    fire(bb, ex["id"], "planning_close")
    m = meta(ex["id"])
    assert m["status"] == sm.DISMISSED and m["terminalReason"] == "NO_VALID_DRAW"


# ---------------------------------------------------------------- withdrawal during planning (§3.3)
def test_withdrawal_redraws_with_minimum_change(bb):
    ex = drawn(bb, 8)
    before = mapping(ex["id"])
    pids = users_of(ex["id"])
    gone = pids["a3"]
    s, body, _ = withdraw(ex["id"], "a3")
    assert s == 200 and body["status"] == "withdrawn"
    assert meta(ex["id"])["drawStale"] is True
    assert my_assignment(ex["id"], "a0")[1]["status"] == "recalculating"
    assert DRAW.call("GET", f"/exchanges/{ex['id']}/draw", "org")[1]["state"] == "recalculating"
    assert profile("a3")["participatingActive"] == 0

    pump(bb, ex["id"])
    m = meta(ex["id"])
    assert (m["status"], m["currentDrawVersion"], m["drawStale"]) == (sm.DRAW_READY, 2, False)
    after = mapping(ex["id"])
    assert_perfect(after, [p for p in pids.values() if p != gone])
    giver_of_gone = next(g for g, r in before.items() if r == gone)
    changed = {g for g in after if after[g] != before[g]}
    if giver_of_gone != before[gone]:
        assert changed == {giver_of_gone} and after[giver_of_gone] == before[gone]
    # only the changed giver was notified again
    pid_to_uid = {p: u for u, p in pids.items()}
    for g in after:
        kinds = [n["kind"] for n in db.query_prefix(keys.user_pk(pid_to_uid[g]), "NOTIF#")[0]]
        assert kinds.count("assignment_changed") == (1 if g in changed else 0)
    assert items(ex["id"], keys.draw_sk(1))[0]["status"] == "superseded"


def test_withdrawal_leaving_two_dismisses_and_voids_the_draw(bb):
    ex = drawn(bb, 3)
    assert withdraw(ex["id"], "a1")[0] == 200
    pump(bb, ex["id"])
    m = meta(ex["id"])
    assert m["status"] == sm.DISMISSED and m["terminalReason"] == "NOT_ENOUGH_PARTICIPANTS"
    assert items(ex["id"], keys.draw_sk(1))[0]["status"] == "void"
    assert (profile("org")["organizedActive"], profile("org")["participatingActive"]) == (0, 0)
    assert profile("a0")["participatingActive"] == 0 and profile("a1")["participatingActive"] == 0
    assert my_assignment(ex["id"], "a0")[0] == 409


def test_ten_parallel_withdrawals_end_consistent(bb):
    ex = drawn(bb, 15)
    leavers = [f"a{i}" for i in range(10)]
    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(lambda u: withdraw(ex["id"], u)[0], leavers))
    assert results == [200] * 10
    m = meta(ex["id"])
    assert (m["activeCount"], m["withdrawnCount"], m["drawStale"]) == (5, 10, True)
    pump(bb, ex["id"], rounds=20)
    m = meta(ex["id"])
    assert m["status"] == sm.DRAW_READY and m["drawStale"] is False
    assert m["currentDrawVersion"] == 2  # one redraw for the final participant set; later messages no-op
    assert_perfect(mapping(ex["id"]), users_of(ex["id"]).values())


def test_withdrawal_is_closed_once_the_draw_is_locked(bb):
    ex = drawn(bb, 3)
    assert DRAW.call("POST", f"/exchanges/{ex['id']}/finalize", "org")[0] == 200
    s, body, _ = withdraw(ex["id"], "a0")
    assert s == 409 and body["error"]["code"] == "INVALID_PHASE"


# ---------------------------------------------------------------- crash safety (§9.6)
def _crash_on_commit(monkeypatch, times: int = 1):
    real = db.transact
    state = {"left": times}

    def transact(items_, *a, **kw):
        is_commit = any("Update" in it and it["Update"]["Key"]["SK"]["S"].startswith("DRAW#")
                        and ":staging" in it["Update"].get("ExpressionAttributeValues", {}) for it in items_)
        if is_commit and state["left"] > 0:
            state["left"] -= 1
            raise RuntimeError("engine crashed between staging and commit (test)")
        return real(items_, *a, **kw)

    monkeypatch.setattr(db, "transact", transact)


def test_crash_between_stage_and_commit_keeps_readers_on_the_old_draw(bb, monkeypatch):
    ex = drawn(bb, 6)
    before = mapping(ex["id"])
    withdraw(ex["id"], "a4")
    _crash_on_commit(monkeypatch)
    with pytest.raises(RuntimeError):
        pump(bb, ex["id"])
    staged = items(ex["id"], keys.draw_sk(2))
    assert staged and staged[0]["status"] == "staging"
    m = meta(ex["id"])
    assert m["currentDrawVersion"] == 1 and m["drawStale"] is True
    assert my_assignment(ex["id"], "a0")[1]["status"] == "recalculating"  # never the staged draw
    # SQS would redeliver the message: the retry commits
    run_engine([json.dumps({"type": "PARTICIPANT_WITHDREW", "exchangeId": ex["id"]})])
    m = meta(ex["id"])
    assert (m["currentDrawVersion"], m["drawStale"]) == (2, False)
    after = mapping(ex["id"])
    assert len(after) == 5 and before != after


def test_sweep_deletes_an_abandoned_staging_draw(bb, monkeypatch):
    ex = drawn(bb, 4)
    withdraw(ex["id"], "a2")
    _crash_on_commit(monkeypatch)
    with pytest.raises(RuntimeError):
        pump(bb, ex["id"])
    staged = items(ex["id"], keys.draw_sk(2))[0]
    givers = staged["participantIds"]
    assert db.get(keys.assign_pk(ex["id"], givers[0]), keys.draw_sk(2))
    at(REG_CLOSE, 30)  # staged at REG_CLOSE: 30 min is too young
    assert SCHEDULER.handler({"job": "sweep"}, FakeContext())["stagingCleaned"] == 0
    at(REG_CLOSE, 61)
    assert SCHEDULER.handler({"job": "sweep"}, FakeContext())["stagingCleaned"] == 1
    assert not items(ex["id"], keys.draw_sk(2))
    assert all(db.get(keys.assign_pk(ex["id"], g), keys.draw_sk(2)) is None for g in givers)
    assert db.get(keys.assign_pk(ex["id"], givers[0]), keys.draw_sk(1))  # the live draw is untouched


# ---------------------------------------------------------------- finalize / complete / cancel
def test_manual_finalize_locks_the_draw(bb):
    ex = drawn(bb, 4)
    assert DRAW.call("POST", f"/exchanges/{ex['id']}/finalize", "a0")[0] == 403
    s, body, _ = DRAW.call("POST", f"/exchanges/{ex['id']}/finalize", "org")
    assert s == 200 and body["exchangeStatus"] == sm.FINALIZED and "locked" in body["warning"]
    m = meta(ex["id"])
    assert m["status"] == sm.FINALIZED and m["GSI2SK"] == f"{COMPLETE_AT}#{ex['id']}"
    assert items(ex["id"], keys.draw_sk(1))[0]["status"] == "finalized"
    _, mine, _ = my_assignment(ex["id"], "a0")
    assert mine["isProvisional"] is False and mine["purchaseAllowed"] is True
    s, body, _ = DRAW.call("POST", f"/exchanges/{ex['id']}/finalize", "org")
    assert s == 409


def test_finalize_refuses_a_stale_draw_and_a_concurrent_withdrawal(bb):
    ex = drawn(bb, 5)
    # a finalize that validated before the withdrawal can't commit after it (version condition)
    prepared = draws.finalize_items(meta(ex["id"]), actor_user_id="org", reason="test", correlation_id=None)
    withdraw(ex["id"], "a0")
    with pytest.raises(VersionConflict):
        db.transact(prepared)
    s, body, _ = DRAW.call("POST", f"/exchanges/{ex['id']}/finalize", "org")
    assert s == 409 and body["error"]["code"] == "DRAW_INVALID"  # redraw pending
    pump(bb, ex["id"])
    assert DRAW.call("POST", f"/exchanges/{ex['id']}/finalize", "org")[0] == 200


def test_auto_finalize_at_the_planning_deadline_then_auto_complete(bb):
    ex = drawn(bb, 4)
    at(PLANNING_DEADLINE, -1)
    fire(bb, ex["id"], "planning_close")
    assert meta(ex["id"])["status"] == sm.DRAW_READY  # early fire: nothing
    at(PLANNING_DEADLINE)
    fire(bb, ex["id"], "planning_close")
    assert meta(ex["id"])["status"] == sm.FINALIZED
    at(COMPLETE_AT)
    fire(bb, ex["id"], "complete")
    m = meta(ex["id"])
    assert m["status"] == sm.COMPLETED and m["terminalReason"] == "AUTO_COMPLETED"
    assert items(ex["id"], keys.draw_sk(1))[0]["status"] == "finalized"  # completed keeps its draw
    assert profile("org")["organizedActive"] == 0


def test_stale_draw_at_the_deadline_is_redrawn_then_finalized(bb):
    ex = drawn(bb, 5)
    withdraw(ex["id"], "a1")  # its EVT is not routed yet
    at(PLANNING_DEADLINE)
    fire(bb, ex["id"], "planning_close")
    m = meta(ex["id"])
    assert m["status"] == sm.FINALIZED and m["currentDrawVersion"] == 2


def test_manual_complete_only_after_the_exchange_date(bb):
    ex = drawn(bb, 3)
    DRAW.call("POST", f"/exchanges/{ex['id']}/finalize", "org")
    s, body, _ = DRAW.call("POST", f"/exchanges/{ex['id']}/complete", "org")
    assert s == 409
    at(EXCHANGE_AT)
    assert DRAW.call("POST", f"/exchanges/{ex['id']}/complete", "a0")[0] == 403
    s, body, _ = DRAW.call("POST", f"/exchanges/{ex['id']}/complete", "org")
    assert s == 200 and meta(ex["id"])["status"] == sm.COMPLETED


def test_cancel_voids_the_draw_even_when_finalized(bb):
    ex = drawn(bb, 3)
    DRAW.call("POST", f"/exchanges/{ex['id']}/finalize", "org")
    s, body, _ = EXCHANGES.call("POST", f"/exchanges/{ex['id']}/cancel", "org", {})
    assert s == 400 or s == 409  # a reason is required once finalized
    s, body, _ = EXCHANGES.call("POST", f"/exchanges/{ex['id']}/cancel", "org", {"reason": "Party postponed"})
    assert s == 200, body
    pump(bb, ex["id"])
    assert items(ex["id"], keys.draw_sk(1))[0]["status"] == "void"
    assert my_assignment(ex["id"], "a0")[0] == 409


# ---------------------------------------------------------------- gift plan
def test_gift_plan_is_private_and_follows_the_recipient(bb):
    ex = drawn(bb, 6)
    assert WISHLIST.call("PUT", f"/exchanges/{ex['id']}/gift-plan", "a0",
                         {"idea": "Mug", "link": "http://insecure.example"})[0] == 400
    s, plan, _ = WISHLIST.call("PUT", f"/exchanges/{ex['id']}/gift-plan", "a0",
                               {"idea": "Mug", "store": "Market", "estimatedPrice": 600})
    assert s == 200 and plan["idea"] == "Mug"
    assert WISHLIST.call("GET", f"/exchanges/{ex['id']}/gift-plan", "a0")[1]["idea"] == "Mug"
    assert WISHLIST.call("GET", f"/exchanges/{ex['id']}/gift-plan", "a1")[1]["idea"] is None
    pid = users_of(ex["id"])["a0"]
    stored = db.get(keys.assign_pk(ex["id"], pid), keys.plan_sk(plan["recipientParticipantId"]))
    assert stored["idea"] == "Mug"
    # if a0's recipient withdraws, a0 gets a new recipient and starts with an empty plan
    pid_to_uid = {p: u for u, p in users_of(ex["id"]).items()}
    withdraw(ex["id"], pid_to_uid[plan["recipientParticipantId"]])
    assert WISHLIST.call("GET", f"/exchanges/{ex['id']}/gift-plan", "a0")[1] == {"status": "recalculating"}
    pump(bb, ex["id"])
    after = WISHLIST.call("GET", f"/exchanges/{ex['id']}/gift-plan", "a0")[1]
    assert after["recipientParticipantId"] != plan["recipientParticipantId"] and after["idea"] is None
