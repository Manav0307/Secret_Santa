"""Phase 3 end to end: API -> EVT# -> stream router -> engine FIFO -> engine, plus schedules and sweep.

DynamoDB is DynamoDB Local; SQS and EventBridge Scheduler are moto (fixture `bb`). The table stream
is simulated by turning new EVT# items into stream records (the real stream filter is checked separately).
"""

import json
import re

from santa import config, keys
from santa import state_machine as sm
from tests.backbone import (
    ROUTER,
    SCHEDULER,
    at,
    fire,
    pump,
    receive_all,
    route_new_events,
    run_engine,
    schedule_names,
    setup_exchange,
    stream_record,
)
from tests.conftest import BACKEND, FakeContext
from tests.helpers import EXCHANGES, create_exchange, items, join, make_user, meta, profile

ALL_KINDS = ["complete", "draw_autostart", "planning_close", "registration_close"]


def deadline_kinds(bb, exchange_id: str) -> list[str]:
    return [k for k in schedule_names(bb, exchange_id) if not k.startswith("remind-")]


# ---------------------------------------------------------------- stream router
def test_stream_filter_in_template_matches_evt_and_notif_inserts_only():
    text = (BACKEND / "template.yaml").read_text(encoding="utf-8")
    patterns = [json.loads(m) for m in re.findall(r"Pattern: '(\{.*\})'", text)]
    assert patterns == [{"eventName": ["INSERT"], "dynamodb": {"Keys": {"SK": {"S": [{"prefix": p}]}}}}
                        for p in ("EVT#", "NOTIF#")]  # never ASSIGN#, never MODIFY


def test_router_forwards_with_group_and_dedup_ids(bb):
    ex = setup_exchange(bb, active=1)
    bb.routed.clear()
    route_new_events(bb, ex["id"])
    msgs = receive_all(bb, bb.engine_url)
    assert len(msgs) == 1
    body = json.loads(msgs[0]["Body"])
    assert body["type"] == "SCHEDULE_SYNC" and body["exchangeId"] == ex["id"]
    assert body["correlationId"] == "test-request-id"  # API request id carried through
    assert msgs[0]["Attributes"]["MessageGroupId"] == ex["id"]
    assert msgs[0]["Attributes"]["MessageDeduplicationId"] == f"{ex['id']}-sync-v1"


def test_poison_event_is_parked_and_does_not_block_later_records(bb):
    good = {"PK": "EX#X1", "SK": "EVT#2026-12-01T10:00:00Z#2", "eventType": "SCHEDULE_SYNC",
            "exchangeId": "X1", "groupId": "X1", "dedupId": "X1-sync-v1", "payload": {}}
    bad = {"PK": "EX#X1", "SK": "EVT#2026-12-01T10:00:00Z#1", "eventType": "SCHEDULE_SYNC"}  # no group/dedup
    resp = ROUTER.handler({"Records": [stream_record(bad, 1), stream_record(good, 2)]}, FakeContext())
    assert resp == {"batchItemFailures": []}
    parked = receive_all(bb, bb.failures_url)
    assert len(parked) == 1 and json.loads(parked[0]["Body"])["sequenceNumber"] == "1"
    assert len(receive_all(bb, bb.engine_url)) == 1


def test_temporary_sqs_failure_is_reported_for_retry(bb, monkeypatch):
    good = {"PK": "EX#X1", "SK": "EVT#a", "eventType": "T", "exchangeId": "X1", "groupId": "X1", "dedupId": "d1"}
    monkeypatch.setattr(config, "ENGINE_QUEUE_URL", bb.engine_url + "-missing")
    resp = ROUTER.handler({"Records": [stream_record(good, 7), stream_record({**good, "dedupId": "d2"}, 8)]},
                          FakeContext())
    assert resp == {"batchItemFailures": [{"itemIdentifier": "7"}]}


# ---------------------------------------------------------------- SCHEDULE_SYNC
def test_create_creates_registration_and_autostart_schedules(bb):
    ex = setup_exchange(bb, active=1)
    assert deadline_kinds(bb, ex["id"]) == ALL_KINDS
    s = bb.sch.get_schedule(Name=f"ex-{ex['id']}-registration_close", GroupName="secret-santa-test")
    assert s["ScheduleExpression"] == "at(2026-12-06T10:00:00)"
    assert s["FlexibleTimeWindow"] == {"Mode": "OFF"}
    assert s["ActionAfterCompletion"] == "DELETE"
    assert s["Target"]["Arn"] == config.ENGINE_QUEUE_ARN
    assert s["Target"]["SqsParameters"] == {"MessageGroupId": ex["id"]}
    assert json.loads(s["Target"]["Input"])["type"] == "REGISTRATION_DEADLINE"


def test_patch_moves_the_registration_close_schedule(bb):
    ex = setup_exchange(bb, active=1)
    status, body, _ = EXCHANGES.call("PATCH", f"/exchanges/{ex['id']}", "org",
                                     {"registrationDurationHours": 100}, headers={"if-match": '"1"'})
    assert status == 200, body
    pump(bb, ex["id"])
    s = bb.sch.get_schedule(Name=f"ex-{ex['id']}-registration_close", GroupName="secret-santa-test")
    assert s["ScheduleExpression"] == "at(2026-12-05T14:00:00)"


def test_past_deadline_is_sent_immediately_instead_of_scheduled(bb):
    ex = setup_exchange(bb, active=1)
    for name in schedule_names(bb):
        bb.sch.delete_schedule(Name=name, GroupName="secret-santa-test")
    at("2026-12-06T10:00:00Z", 1)
    run_engine([json.dumps({"type": "SCHEDULE_SYNC", "exchangeId": ex["id"]})])
    msgs = receive_all(bb, bb.engine_url)
    assert [json.loads(m["Body"])["type"] for m in msgs] == ["REGISTRATION_DEADLINE"]
    assert deadline_kinds(bb, ex["id"]) == ["complete", "draw_autostart", "planning_close"]


# ---------------------------------------------------------------- REGISTRATION_DEADLINE (§9.8)
def test_registration_close_with_three_active_moves_to_planning(bb):
    ex = setup_exchange(bb, active=3, joined_only=1)
    at("2026-12-06T10:00:00Z")
    fire(bb, ex["id"], "registration_close")
    m = meta(ex["id"])
    assert m["status"] == sm.PLANNING
    assert (m["GSI2PK"], m["GSI2SK"]) == ("SCHED#PLANNING", f"2026-12-07T10:00:00Z#{ex['id']}")  # autostart next
    expired = [p for p in items(ex["id"], "PART#") if p["status"] == "expired"]
    assert len(expired) == 1 and profile("j0")["participatingActive"] == 0
    assert m["joinedCount"] == 3

    before = meta(ex["id"])
    fire(bb, ex["id"], "registration_close")  # duplicate fire: nothing changes
    assert meta(ex["id"]) == before


def test_registration_close_before_deadline_changes_nothing(bb):
    ex = setup_exchange(bb, active=3)
    at("2026-12-06T09:59:00Z")
    fire(bb, ex["id"], "registration_close")
    assert meta(ex["id"])["status"] == sm.REGISTRATION and meta(ex["id"])["version"] == 1


def test_registration_close_with_two_active_dismisses_and_cleans_up(bb):
    ex = setup_exchange(bb, active=2)
    assert profile("org")["organizedActive"] == 1 and profile("a0")["participatingActive"] == 1
    at("2026-12-06T10:00:00Z")
    fire(bb, ex["id"], "registration_close")
    m = meta(ex["id"])
    assert m["status"] == sm.DISMISSED and m["terminalReason"] == "NOT_ENOUGH_PARTICIPANTS"
    assert m["GSI2PK"] == keys.PURGE and m["GSI2SK"].startswith("2027-03-06T10:00:00Z#")  # +90 days
    assert m["countersReleased"] is True
    assert schedule_names(bb) == []
    assert (profile("org")["organizedActive"], profile("org")["participatingActive"]) == (0, 0)
    assert profile("a0")["participatingActive"] == 0


# ---------------------------------------------------------------- DRAW_AUTOSTART
def test_draw_autostart_requests_the_draw_once(bb):
    ex = setup_exchange(bb, active=3)
    at("2026-12-06T10:00:00Z")
    fire(bb, ex["id"], "registration_close")
    at("2026-12-07T10:00:00Z")
    fire(bb, ex["id"], "draw_autostart")
    m = meta(ex["id"])
    assert m["drawRequestedAt"] == "2026-12-07T10:00:00Z" and m["drawRequestedBy"] == "auto"
    assert m["GSI2SK"] == f"{m['planningDeadline']}#{ex['id']}"
    version = m["version"]
    fire(bb, ex["id"], "draw_autostart")
    assert meta(ex["id"])["version"] == version


def test_zero_hour_autostart_requests_the_draw_at_registration_close(bb):
    ex = setup_exchange(bb, active=3, drawAutoStartHours=0)
    assert deadline_kinds(bb, ex["id"]) == ["complete", "planning_close", "registration_close"]
    at("2026-12-06T10:00:00Z")
    fire(bb, ex["id"], "registration_close")
    m = meta(ex["id"])
    assert m["status"] == sm.DRAW_READY and m["drawRequestedBy"] == "auto"  # the draw ran (Phase 4)


# ---------------------------------------------------------------- EXCHANGE_TERMINATED (§9.12 partial)
def test_cancel_deletes_schedules_and_releases_counters_exactly_once(bb):
    ex = setup_exchange(bb, active=3, joined_only=1)
    status, body, _ = EXCHANGES.call("POST", f"/exchanges/{ex['id']}/cancel", "org", {})
    assert status == 200, body
    pump(bb, ex["id"])
    assert schedule_names(bb) == []
    assert profile("org")["organizedActive"] == 0
    for u in ("org", "a0", "a1", "j0"):
        assert profile(u)["participatingActive"] == 0, u
    m = meta(ex["id"])
    assert m["countersReleased"] is True and m["GSI2PK"] == keys.PURGE

    # replay the termination event (e.g. after the 5-minute dedup window): no double decrement
    make_user("other")
    other = create_exchange("other")
    pump(bb, other["id"])
    assert join("a0", other["inviteCode"])[0] == 201
    run_engine([json.dumps({"type": "EXCHANGE_TERMINATED", "exchangeId": ex["id"]})])
    assert profile("a0")["participatingActive"] == 1
    assert profile("org")["organizedActive"] == 0


# ---------------------------------------------------------------- sweep / daily
def test_sweep_sends_overdue_deadlines_with_the_schedule_body(bb):
    ex = setup_exchange(bb, active=3)
    at("2026-12-06T09:59:00Z")
    assert SCHEDULER.handler({"job": "sweep"}, FakeContext())["sent"] == 0
    at("2026-12-06T10:03:00Z")
    assert SCHEDULER.handler({"job": "sweep"}, FakeContext())["sent"] == 1
    s = bb.sch.get_schedule(Name=f"ex-{ex['id']}-registration_close", GroupName="secret-santa-test")
    bb.sqs.send_message(QueueUrl=bb.engine_url, MessageBody=s["Target"]["Input"], MessageGroupId=ex["id"])
    msgs = receive_all(bb, bb.engine_url)
    assert len(msgs) == 1  # schedule + sweep collapse through content-based deduplication
    run_engine([msgs[0]["Body"]])
    pump(bb, ex["id"])
    assert meta(ex["id"])["status"] == sm.PLANNING
    assert SCHEDULER.handler({"job": "sweep"}, FakeContext())["sent"] == 0  # next deadline is in the future


def test_sweep_catches_draw_autostart_in_planning(bb):
    ex = setup_exchange(bb, active=3)
    at("2026-12-06T10:00:00Z")
    fire(bb, ex["id"], "registration_close")
    at("2026-12-07T10:04:00Z")
    assert SCHEDULER.handler({"job": "sweep"}, FakeContext())["sent"] == 1
    body = json.loads(receive_all(bb, bb.engine_url)[0]["Body"])
    assert body["type"] == "DRAW_AUTOSTART" and body["deadline"] == "2026-12-07T10:00:00Z"


def test_daily_job_resets_invite_rotation_counters(bb):
    ex = setup_exchange(bb, active=1)
    for _ in range(2):
        assert EXCHANGES.call("POST", f"/exchanges/{ex['id']}/invite/rotate", "org")[0] == 200
    assert meta(ex["id"])["inviteRotationsToday"] == 2
    assert SCHEDULER.handler({"job": "daily"}, FakeContext())["inviteCountersReset"] == 1
    assert meta(ex["id"])["inviteRotationsToday"] == 0


# ---------------------------------------------------------------- dispatch
def test_later_phase_and_unknown_messages_are_acknowledged(bb):
    ex = setup_exchange(bb, active=1)
    version = meta(ex["id"])["version"]
    run_engine([json.dumps({"type": t, "exchangeId": ex["id"]}) for t in
                ("PLANNING_DEADLINE", "NOTIFY_ALL", "SOMETHING_ELSE", "DRAW_REQUESTED")] + ["not json"])
    run_engine([json.dumps({"type": "REGISTRATION_DEADLINE", "exchangeId": "missing"})])
    assert meta(ex["id"])["version"] == version
