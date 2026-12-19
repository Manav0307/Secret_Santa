"""Phase 5: infeasibility resolution end to end (design §3.7, §5.1, §6.2, §6.3; test plan §9.1, §9.3)."""

import json
from datetime import timedelta

from santa import clock, db, keys, resolution, schedules
from santa import state_machine as sm
from tests.backbone import GROUP, SCHEDULER, at, fire, pump, run_engine, schedule_names, setup_exchange
from tests.conftest import FakeContext
from tests.helpers import EXCHANGES, MEMBERSHIP, RESTRICTIONS, Api, items, meta

DRAW = Api("api_draw")
RES = Api("api_resolution")
REG_CLOSE, PLANNING_DEADLINE = "2026-12-06T10:00:00Z", "2026-12-10T10:00:00Z"


# ---------------------------------------------------------------- helpers
def pids_of(ex_id: str) -> dict[str, str]:
    return {p["userId"]: p["participantId"] for p in items(ex_id, "PART#") if p["status"] == "active"}


def restrict(ex_id: str, owner: str, other: str, direction: str = "NOT_GIVE_TO") -> None:
    s, body, _ = RESTRICTIONS.call("POST", f"/exchanges/{ex_id}/restrictions", owner,
                                   {"otherParticipantId": pids_of(ex_id)[other], "direction": direction})
    assert s == 201, body


def blocked(bb, n: int = 4, extra=(), **overrides) -> dict:
    """org refuses to give to a0, a1, a2: no valid draw until one of those is relaxed."""
    ex = setup_exchange(bb, active=n, **overrides)
    for other in ("a0", "a1", "a2"):
        restrict(ex["id"], "org", other)
    for owner, other, direction in extra:
        restrict(ex["id"], owner, other, direction)
    at(REG_CLOSE)
    fire(bb, ex["id"], "registration_close")
    return ex


def request_draw(bb, ex: dict) -> None:
    s, body, _ = DRAW.call("POST", f"/exchanges/{ex['id']}/draw", "org")
    assert s == 202, body
    pump(bb, ex["id"])


def my_props(ex_id: str, uid: str) -> list[dict]:
    s, body, _ = RES.call("GET", f"/exchanges/{ex_id}/resolution/my-proposals", uid)
    assert s == 200, body
    return body["proposals"]


def respond(ex_id: str, uid: str, proposal_id: str, decision: str):
    return RES.call("POST", f"/exchanges/{ex_id}/resolution/proposals/{proposal_id}/respond", uid,
                    {"decision": decision})


def summary(ex_id: str) -> dict:
    s, body, _ = RES.call("GET", f"/exchanges/{ex_id}/resolution", "org")
    assert s == 200, body
    return body


def restr_status(ex_id: str) -> dict[str, str]:
    return {r["SK"]: r["status"] for r in items(ex_id, "RESTR#")}


def notif_kinds(uid: str) -> list[str]:
    found, _ = db.query_prefix(keys.user_pk(uid), "NOTIF#", consistent=True)
    return [n["kind"] for n in found]


def answer_all(bb, ex: dict, decision: str, users=("org", "a0", "a1", "a2", "a3")) -> None:
    for uid in users:
        for p in my_props(ex["id"], uid):
            s, body, _ = respond(ex["id"], uid, p["proposalId"], decision)
            assert s == 200, body
    pump(bb, ex["id"])


# ---------------------------------------------------------------- scenario A: accept -> draw
def test_infeasible_draw_opens_a_round_and_acceptance_draws(bb):
    ex = blocked(bb)
    request_draw(bb, ex)
    m = meta(ex["id"])
    assert m["status"] == sm.RESOLUTION_PENDING and m["activeCycle"] == 1 and m["activeRound"] == 1
    assert DRAW.call("GET", f"/exchanges/{ex['id']}/draw", "org")[1]["state"] == "needs_consent"
    assert schedules.round_expire_kind(1, 1) in schedule_names(bb, ex["id"])

    s = summary(ex["id"])
    assert s["minimumChangesRequired"] == 1 and s["participantsAffected"] == 1
    assert s["optimalSolutionsFound"] == 3 and s["approvals"]["pending"] == 1
    assert s["dismissalRisk"] == "MEDIUM" and s["lastSolverResult"] == "OPTIMAL"
    rnd = db.get(keys.ex_pk(ex["id"]), keys.round_sk(1, 1))
    assert len(rnd["candidates"]) == 3 and [c["selected"] for c in rnd["candidates"]] == [True, False, False]

    for uid in ("a0", "a1", "a2"):
        assert my_props(ex["id"], uid) == []
    [prop] = my_props(ex["id"], "org")
    assert prop["message"] == resolution.NEUTRAL_MESSAGE and prop["restriction"]["direction"] == "NOT_GIVE_TO"
    assert prop["restriction"]["otherDisplayName"]
    assert "consent_requested" in notif_kinds("org")

    assert respond(ex["id"], "org", prop["proposalId"], "ACCEPT")[0] == 200
    assert respond(ex["id"], "org", prop["proposalId"], "ACCEPT")[0] == 409  # answered once only
    pump(bb, ex["id"])
    m = meta(ex["id"])
    assert m["status"] == sm.DRAW_READY and not m["activeRound"]
    relaxed = [sk for sk, st in restr_status(ex["id"]).items() if st == "relaxed"]
    assert len(relaxed) == 1, "exactly the agreed restriction is relaxed"
    assert db.get(keys.ex_pk(ex["id"]), keys.round_sk(1, 1))["status"] == "approved"
    assert db.get(keys.ex_pk(ex["id"]), keys.cycle_sk(1))["status"] == "resolved"
    assert schedules.round_expire_kind(1, 1) not in schedule_names(bb, ex["id"])
    # org can only give to the person whose restriction was relaxed
    recipient = relaxed[0].rsplit("#", 1)[1]
    assign = db.get(keys.assign_pk(ex["id"], pids_of(ex["id"])["org"]), keys.draw_sk(m["currentDrawVersion"]))
    assert assign["recipientPid"] == recipient


# ---------------------------------------------------------------- scenarios B + C: decline -> next round -> proven
def test_declines_lock_and_exhausting_every_option_is_proven_infeasible(bb):
    ex = blocked(bb)
    request_draw(bb, ex)
    proposed = []
    for rnd in (1, 2, 3):
        m = meta(ex["id"])
        assert m["status"] == sm.RESOLUTION_PENDING and m["activeRound"] == rnd
        [prop] = my_props(ex["id"], "org")
        proposed.append(prop["restriction"]["id"])
        old_id = prop["proposalId"]
        assert respond(ex["id"], "org", old_id, "DECLINE")[0] == 200
        pump(bb, ex["id"])
        assert db.get(keys.ex_pk(ex["id"]), keys.round_sk(1, rnd))["status"] == "rejected"
        assert respond(ex["id"], "org", old_id, "ACCEPT")[0] in (404, 409)  # old round is closed
    assert len(set(proposed)) == 3, "a declined restriction is never proposed again in the cycle"
    assert {i["reason"] for i in items(ex["id"], "LOCK#0001#")} == {"declined"}
    assert len(items(ex["id"], "LOCK#0001#")) == 3
    m = meta(ex["id"])
    assert m["status"] == sm.DISMISSED and m["terminalReason"] == "PROVEN_INFEASIBLE"
    assert all(st == "active" for st in restr_status(ex["id"]).values()), "nothing was relaxed"
    assert db.get(keys.ex_pk(ex["id"]), keys.cycle_sk(1))["status"] == "dismissed"
    assert schedule_names(bb, ex["id"]) == []


# ---------------------------------------------------------------- bundle rule
def test_partial_approval_changes_nothing_and_a_decline_locks_only_the_decliner(bb):
    # Three people, both 3-cycles blocked twice: every valid draw needs two restrictions of two owners.
    ex = setup_exchange(bb, active=3)
    restrict(ex["id"], "org", "a0")                        # org -> a0   (owner org)
    restrict(ex["id"], "a1", "a0", "NOT_RECEIVE_FROM")     # a0 -> a1   (owner a1)
    restrict(ex["id"], "a1", "org", "NOT_RECEIVE_FROM")    # org -> a1  (owner a1)
    restrict(ex["id"], "a0", "org")                        # a0 -> org  (owner a0)
    at(REG_CLOSE)
    fire(bb, ex["id"], "registration_close")
    request_draw(bb, ex)
    assert summary(ex["id"])["minimumChangesRequired"] == 2
    owners = {uid: my_props(ex["id"], uid) for uid in ("org", "a0", "a1")}
    asked = [uid for uid, ps in owners.items() if ps]
    assert len(asked) == 2
    first, second = asked
    assert respond(ex["id"], first, owners[first][0]["proposalId"], "ACCEPT")[0] == 200
    pump(bb, ex["id"])
    assert meta(ex["id"])["status"] == sm.RESOLUTION_PENDING
    assert all(st == "active" for st in restr_status(ex["id"]).values()), "partial approval changed something"
    assert summary(ex["id"])["approvals"] == {"accepted": 1, "declined": 0, "pending": 1, "expired": 0}

    assert respond(ex["id"], second, owners[second][0]["proposalId"], "DECLINE")[0] == 200
    pump(bb, ex["id"])
    assert all(st == "active" for st in restr_status(ex["id"]).values())
    pid = pids_of(ex["id"])
    [lock] = items(ex["id"], "LOCK#0001#")
    assert lock["SK"].split("#")[2] == pid[second] and lock["reason"] == "declined"
    [consent] = items(ex["id"], "CONSENT#0001#")
    assert consent["SK"].split("#")[2] == pid[first]
    assert meta(ex["id"])["activeRound"] == 2  # the other way round the blocked cycles
    assert summary(ex["id"])["rejectedRoundsThisCycle"] == 1


def test_retained_consent_is_auto_accepted(bb):
    ex = blocked(bb)
    org = pids_of(ex["id"])["org"]
    for r in items(ex["id"], "RESTR#"):  # org already agreed to all three earlier in this cycle
        db.table().put_item(Item={"PK": keys.ex_pk(ex["id"]), "SK": keys.consent_sk(
            1, keys.rkey(org, r["giverPid"], r["recipientPid"])), "type": "CONSENT"})
    request_draw(bb, ex)
    m = meta(ex["id"])
    assert m["status"] == sm.DRAW_READY
    [prop] = items(ex["id"], "PROP#")
    assert prop["autoAccepted"] is True and prop["status"] == "accepted"
    assert "consent_requested" not in notif_kinds("org")


# ---------------------------------------------------------------- expiry
def test_no_answer_by_the_round_deadline_counts_as_a_decline(bb):
    ex = blocked(bb)
    request_draw(bb, ex)
    rnd = db.get(keys.ex_pk(ex["id"]), keys.round_sk(1, 1))
    assert rnd["expiresAt"] == clock.iso(clock.parse(REG_CLOSE) + timedelta(hours=24))  # consent window
    clock.set_now(clock.parse(rnd["expiresAt"]) + timedelta(seconds=1))
    assert my_props(ex["id"], "org") == []  # an expired proposal is no longer offered
    fire(bb, ex["id"], schedules.round_expire_kind(1, 1))
    assert db.get(keys.ex_pk(ex["id"]), keys.round_sk(1, 1))["status"] == "expired"
    [lock] = items(ex["id"], "LOCK#0001#")
    assert lock["reason"] == "expired"
    assert [p["status"] for p in items(ex["id"], "PROP#0001#0001#")] == ["expired"]
    assert meta(ex["id"])["activeRound"] == 2


def test_late_answer_is_refused(bb):
    ex = blocked(bb)
    request_draw(bb, ex)
    [prop] = my_props(ex["id"], "org")
    rnd = db.get(keys.ex_pk(ex["id"]), keys.round_sk(1, 1))
    clock.set_now(clock.parse(rnd["expiresAt"]) + timedelta(seconds=1))
    assert respond(ex["id"], "org", prop["proposalId"], "ACCEPT")[0] == 409


def test_sweep_delivers_a_missed_round_expiry(bb):
    ex = blocked(bb)
    request_draw(bb, ex)
    rnd = db.get(keys.ex_pk(ex["id"]), keys.round_sk(1, 1))
    bb.sch.delete_schedule(Name=schedules.name(ex["id"], schedules.round_expire_kind(1, 1)), GroupName=GROUP)
    clock.set_now(clock.parse(rnd["expiresAt"]) + timedelta(minutes=1))
    SCHEDULER.handler({"job": "sweep"}, FakeContext())
    pump(bb, ex["id"])
    assert db.get(keys.ex_pk(ex["id"]), keys.round_sk(1, 1))["status"] == "expired"


# ---------------------------------------------------------------- withdrawal, cancel, deadline
def test_withdrawal_mid_round_starts_a_new_cycle(bb):
    ex = blocked(bb, n=5, extra=[("a3", "org", "NOT_RECEIVE_FROM")])  # org -> a3 blocked by a3
    request_draw(bb, ex)
    assert meta(ex["id"])["activeCycle"] == 1
    s, body, _ = MEMBERSHIP.call("POST", f"/exchanges/{ex['id']}/withdraw", "a3", {})
    assert s == 200, body
    assert db.get(keys.ex_pk(ex["id"]), keys.round_sk(1, 1))["status"] == "superseded"
    pump(bb, ex["id"])
    m = meta(ex["id"])
    assert m["status"] == sm.RESOLUTION_PENDING and m["activeCycle"] == 2 and m["activeRound"] == 1
    assert db.get(keys.ex_pk(ex["id"]), keys.cycle_sk(1))["status"] == "superseded"
    assert all(p["status"] == "superseded" for p in items(ex["id"], "PROP#0001#"))
    kinds = schedule_names(bb, ex["id"])
    assert schedules.round_expire_kind(1, 1) not in kinds and schedules.round_expire_kind(2, 1) in kinds


def test_planning_deadline_during_an_open_round_dismisses(bb):
    ex = blocked(bb, consentWindowHours=24)
    request_draw(bb, ex)
    at(PLANNING_DEADLINE)
    fire(bb, ex["id"], "planning_close")
    m = meta(ex["id"])
    assert m["status"] == sm.DISMISSED and m["terminalReason"] == "RESOLUTION_NOT_COMPLETED"
    assert db.get(keys.ex_pk(ex["id"]), keys.round_sk(1, 1))["status"] == "superseded"
    assert all(p["status"] == "superseded" for p in items(ex["id"], "PROP#"))
    assert schedule_names(bb, ex["id"]) == []


def test_cancel_during_an_open_round_supersedes_it(bb):
    ex = blocked(bb)
    request_draw(bb, ex)
    [prop] = my_props(ex["id"], "org")
    s, body, _ = EXCHANGES.call("POST", f"/exchanges/{ex['id']}/cancel", "org", {})
    assert s == 200, body
    assert respond(ex["id"], "org", prop["proposalId"], "ACCEPT")[0] == 409
    pump(bb, ex["id"])
    assert db.get(keys.ex_pk(ex["id"]), keys.round_sk(1, 1))["status"] == "superseded"
    assert schedule_names(bb, ex["id"]) == []


def test_too_little_time_left_starts_no_round(bb):
    ex = blocked(bb)
    clock.set_now(clock.parse(PLANNING_DEADLINE) - timedelta(hours=6, minutes=30))  # 30 min < 1 h minimum
    request_draw(bb, ex)
    m = meta(ex["id"])
    assert m["status"] == sm.PLANNING and not items(ex["id"], "ROUND#")
    assert "resolution_out_of_time" in notif_kinds("org")
    at(PLANNING_DEADLINE)
    fire(bb, ex["id"], "planning_close")
    assert meta(ex["id"])["terminalReason"] == "NO_VALID_DRAW"


def test_round_never_outlives_the_deadline_buffer(bb):
    ex = blocked(bb)
    clock.set_now(clock.parse(PLANNING_DEADLINE) - timedelta(hours=20))  # window 24 h > time left
    request_draw(bb, ex)
    rnd = db.get(keys.ex_pk(ex["id"]), keys.round_sk(1, 1))
    assert rnd["expiresAt"] == clock.iso(clock.parse(PLANNING_DEADLINE) - timedelta(hours=6))
    assert summary(ex["id"])["dismissalRisk"] == "HIGH"


# ---------------------------------------------------------------- solver timeouts
def test_solver_timeout_retries_then_tells_the_organizer_and_never_dismisses(bb):
    ex = blocked(bb)
    bb.solver.relax_status = "UNKNOWN"
    request_draw(bb, ex)
    m = meta(ex["id"])
    assert m["status"] == sm.PLANNING and m["lastSolverResult"] == "UNKNOWN"
    assert db.get(keys.ex_pk(ex["id"]), keys.round_sk(1, 1))["status"] == "undetermined"
    assert schedules.SOLVER_RETRY in schedule_names(bb, ex["id"])
    assert DRAW.call("GET", f"/exchanges/{ex['id']}/draw", "org")[1]["state"] == "undetermined"
    fire(bb, ex["id"], schedules.SOLVER_RETRY)
    m = meta(ex["id"])
    assert m["status"] == sm.PLANNING, "an undetermined result never dismisses"
    assert "draw_undetermined" in notif_kinds("org")
    assert len(items(ex["id"], "ROUND#")) == 2
    # the solver recovers on a later retry: the round starts normally
    bb.solver.relax_status = None
    run_engine([schedules.deadline_message(ex["id"], schedules.SOLVER_RETRY, clock.now_iso())])
    pump(bb, ex["id"])
    assert meta(ex["id"])["status"] == sm.RESOLUTION_PENDING


# ---------------------------------------------------------------- privacy
def test_summary_is_aggregate_only_and_proposals_are_owner_only(bb):
    ex = blocked(bb)
    request_draw(bb, ex)
    text = json.dumps(summary(ex["id"]))
    for p in items(ex["id"], "PART#"):
        assert p["participantId"] not in text and p["displayName"] not in text
    assert "rkeys" not in text and "restriction" not in text
    assert RES.call("GET", f"/exchanges/{ex['id']}/resolution", "a0")[0] == 403
    assert RES.call("GET", f"/exchanges/{ex['id']}/resolution", "stranger")[0] == 404
    [prop] = my_props(ex["id"], "org")
    for uid in ("a0", "a1"):  # someone else's proposal id never resolves to the owner's item
        assert respond(ex["id"], uid, prop["proposalId"], "DECLINE")[0] == 404
    assert respond(ex["id"], "org", "not-a-token", "ACCEPT")[0] == 404
    assert respond(ex["id"], "org", prop["proposalId"], "MAYBE")[0] == 400
    assert meta(ex["id"])["status"] == sm.RESOLUTION_PENDING
    assert [p["status"] for p in items(ex["id"], "PROP#")] == ["pending"]


# ---------------------------------------------------------------- consent reminder (Phase 6)
def test_consent_reminder_fires_halfway_and_only_while_an_answer_is_pending(bb):
    ex = blocked(bb)
    request_draw(bb, ex)
    kind = schedules.consent_reminder_kind(1, 1)
    sched = bb.sch.get_schedule(Name=schedules.name(ex["id"], kind), GroupName=GROUP)
    assert sched["ScheduleExpression"] == "at(2026-12-06T22:00:00)"  # halfway through the 24 h window
    at("2026-12-06T22:00:00Z")
    fire(bb, ex["id"], kind)
    assert notif_kinds("org").count("consent_reminder") == 1
    assert "consent_reminder" not in notif_kinds("a0")
    [prop] = my_props(ex["id"], "org")
    respond(ex["id"], "org", prop["proposalId"], "DECLINE")
    pump(bb, ex["id"])
    assert kind not in schedule_names(bb, ex["id"])  # closed round: its reminder is gone
