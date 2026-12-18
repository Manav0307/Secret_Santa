"""Phase 3 end to end: API -> EVT# -> stream router -> engine FIFO -> engine, plus schedules and sweep.

DynamoDB is DynamoDB Local; SQS and EventBridge Scheduler are moto. The table stream is simulated
by turning new EVT# items into stream records (the real stream filter is checked separately).
"""

import json
import re
from datetime import timedelta
from types import SimpleNamespace

import boto3
import pytest
from boto3.dynamodb.types import TypeSerializer
from moto import mock_aws

from santa import aws, clock, config, db, keys, schedules
from santa import state_machine as sm
from tests.conftest import BACKEND, FakeContext, load_function
from tests.helpers import EXCHANGES, create_exchange, items, join, join_and_confirm, make_user, meta, profile

REGION = "ap-southeast-2"
_ser = TypeSerializer()
ROUTER = load_function("stream_router")
ENGINE = load_function("exchange_engine")
SCHEDULER = load_function("scheduler")


# ---------------------------------------------------------------- fixtures / plumbing
@pytest.fixture
def bb(table, monkeypatch):
    with mock_aws():
        sqs = boto3.client("sqs", region_name=REGION)
        engine_url = sqs.create_queue(QueueName="engine-test.fifo", Attributes={
            "FifoQueue": "true", "ContentBasedDeduplication": "true"})["QueueUrl"]
        failures_url = sqs.create_queue(QueueName="stream-failures-test")["QueueUrl"]
        engine_arn = sqs.get_queue_attributes(QueueUrl=engine_url,
                                              AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
        sch = boto3.client("scheduler", region_name=REGION)
        sch.create_schedule_group(Name="secret-santa-test")
        monkeypatch.setattr(config, "ENGINE_QUEUE_URL", engine_url)
        monkeypatch.setattr(config, "ENGINE_QUEUE_ARN", engine_arn)
        monkeypatch.setattr(config, "STREAM_FAILURES_QUEUE_URL", failures_url)
        monkeypatch.setattr(config, "SCHEDULE_GROUP", "secret-santa-test")
        monkeypatch.setattr(config, "SCHEDULER_ROLE_ARN", "arn:aws:iam::123456789012:role/scheduler-test")
        aws.set_client("sqs", sqs)
        aws.set_client("scheduler", sch)
        try:
            yield SimpleNamespace(sqs=sqs, sch=sch, engine_url=engine_url, failures_url=failures_url, routed=set())
        finally:
            aws.set_client("sqs", None)
            aws.set_client("scheduler", None)


def stream_record(item: dict, seq: int) -> dict:
    return {"eventID": f"e{seq}", "eventName": "INSERT", "dynamodb": {
        "Keys": {"PK": {"S": item["PK"]}, "SK": {"S": item["SK"]}},
        "NewImage": {k: _ser.serialize(db.to_dynamo(v)) for k, v in item.items()},
        "SequenceNumber": str(seq)}}


def route_new_events(bb, exchange_id: str) -> dict:
    """Feed EVT# items not yet seen through the router, as the stream would."""
    new = [e for e in items(exchange_id, "EVT#") if e["SK"] not in bb.routed]
    bb.routed |= {e["SK"] for e in new}
    return ROUTER.handler({"Records": [stream_record(e, i) for i, e in enumerate(new)]}, FakeContext())


def receive_all(bb, url) -> list[dict]:
    out = []
    while True:
        msgs = bb.sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10,
                                      AttributeNames=["All"]).get("Messages", [])
        if not msgs:
            return out
        for m in msgs:
            out.append(m)
            bb.sqs.delete_message(QueueUrl=url, ReceiptHandle=m["ReceiptHandle"])


def run_engine(bodies: list[str]) -> None:
    for b in bodies:  # BatchSize 1, like the real event source mapping
        ENGINE.handler({"Records": [{"body": b}]}, FakeContext())


def pump(bb, exchange_id: str, rounds: int = 5) -> None:
    """Route events and run the engine until nothing new happens."""
    for _ in range(rounds):
        route_new_events(bb, exchange_id)
        msgs = receive_all(bb, bb.engine_url)
        if not msgs:
            return
        run_engine([m["Body"] for m in msgs])


def schedule_names(bb) -> list[str]:
    resp = bb.sch.list_schedules(GroupName="secret-santa-test")
    return sorted(s["Name"] for s in resp["Schedules"])


def fire(bb, exchange_id: str, kind: str) -> None:
    """Deliver what the schedule `ex-<id>-<kind>` would send."""
    s = bb.sch.get_schedule(Name=schedules.name(exchange_id, kind), GroupName="secret-santa-test")
    run_engine([s["Target"]["Input"]])
    pump(bb, exchange_id)


def at(iso: str, minutes: int = 0) -> None:
    clock.set_now(clock.parse(iso) + timedelta(minutes=minutes))


def setup_exchange(bb, active: int, joined_only: int = 0, **overrides) -> dict:
    make_user("org")
    ex = create_exchange("org", **overrides)
    for i in range(active - 1):  # the organizer is already active
        make_user(f"a{i}")
        join_and_confirm(f"a{i}", ex)
    for i in range(joined_only):
        make_user(f"j{i}")
        status, body, _ = join(f"j{i}", ex["inviteCode"])
        assert status == 201, body
    pump(bb, ex["id"])
    return ex


# ---------------------------------------------------------------- stream router
def test_stream_filter_in_template_matches_evt_inserts_only():
    text = (BACKEND / "template.yaml").read_text(encoding="utf-8")
    pattern = json.loads(re.search(r"Pattern: '(\{.*\})'", text).group(1))
    assert pattern == {"eventName": ["INSERT"], "dynamodb": {"Keys": {"SK": {"S": [{"prefix": "EVT#"}]}}}}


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
    assert schedule_names(bb) == [f"ex-{ex['id']}-draw_autostart", f"ex-{ex['id']}-registration_close"]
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
    assert schedule_names(bb) == [f"ex-{ex['id']}-draw_autostart"]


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
    assert schedule_names(bb) == [f"ex-{ex['id']}-registration_close"]
    at("2026-12-06T10:00:00Z")
    fire(bb, ex["id"], "registration_close")
    m = meta(ex["id"])
    assert m["status"] == sm.PLANNING and m["drawRequestedBy"] == "auto"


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
