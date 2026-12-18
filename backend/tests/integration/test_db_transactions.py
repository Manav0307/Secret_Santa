"""The shared transaction helpers against DynamoDB Local: condition failures become domain errors."""

import pytest

from santa import db, idempotency, keys
from santa import state_machine as sm
from santa.errors import AlreadyExists, InvalidPhase, UserLimitReached, ValidationError, VersionConflict

pytestmark = pytest.mark.integration


def put_meta(table, status="REGISTRATION", version=1):
    item = {"PK": keys.ex_pk("E1"), "SK": keys.META, "type": "EXCHANGE", "exchangeId": "E1",
            "status": status, "version": version, "organizerId": "u1",
            "registrationDeadline": "2026-12-05T00:00:00Z", "drawAutoStartAt": "2026-12-06T00:00:00Z",
            "planningDeadline": "2026-12-10T00:00:00Z", "exchangeAt": "2026-12-25T12:00:00Z"}
    table.put_item(Item=item)
    return db.get(keys.ex_pk("E1"), keys.META)


def test_transition_commits_status_version_audit(table):
    meta = put_meta(table)
    db.transact(sm.transition(meta, "PLANNING"))
    after = db.get(keys.ex_pk("E1"), keys.META)
    assert after["status"] == "PLANNING" and after["version"] == 2
    assert after["GSI2PK"] == "SCHED#PLANNING"
    audits, _ = db.query_prefix(keys.ex_pk("E1"), "AUDIT#")
    assert len(audits) == 1 and audits[0]["eventType"] == "STATUS_CHANGED"


def test_stale_version_is_version_conflict(table):
    meta = put_meta(table)
    table.update_item(Key={"PK": "EX#E1", "SK": "META"}, UpdateExpression="SET version = :v",
                      ExpressionAttributeValues={":v": 2})
    with pytest.raises(VersionConflict):
        db.transact(sm.transition(meta, "PLANNING"))
    assert db.query_prefix(keys.ex_pk("E1"), "AUDIT#")[0] == []  # nothing else was written


def test_changed_status_is_invalid_phase(table):
    meta = put_meta(table)
    table.update_item(Key={"PK": "EX#E1", "SK": "META"}, UpdateExpression="SET #s = :s",
                      ExpressionAttributeNames={"#s": "status"}, ExpressionAttributeValues={":s": "CANCELLED"})
    with pytest.raises(InvalidPhase):
        db.transact(sm.transition(meta, "PLANNING"))


def test_terminal_transition_writes_event(table):
    meta = put_meta(table)
    db.transact(sm.transition(meta, "CANCELLED", actor_user_id="u1", reason="ORGANIZER_CANCELLED"))
    events, _ = db.query_prefix(keys.ex_pk("E1"), "EVT#")
    assert [e["eventType"] for e in events] == ["EXCHANGE_TERMINATED"]
    assert db.get(keys.ex_pk("E1"), keys.META)["GSI2PK"] == "PURGE"


def test_counter_limit_maps_to_domain_error(table):
    table.put_item(Item={"PK": "USER#u1", "SK": "PROFILE", "organizedActive": 10})
    item = db.update("USER#u1", "PROFILE", "ADD organizedActive :one",
                     condition="organizedActive < :max", values={":one": 1, ":max": 10},
                     on_fail=UserLimitReached())
    with pytest.raises(UserLimitReached):
        db.transact([item])


def test_default_on_fail_is_already_exists(table):
    table.put_item(Item={"PK": "INVITE#abc", "SK": "INVITE"})
    with pytest.raises(AlreadyExists):
        db.transact([db.put({"PK": "INVITE#abc", "SK": "INVITE"}, condition="attribute_not_exists(PK)")])


def test_idempotency_record_and_replay(table):
    h = idempotency.request_hash("POST", "/exchanges", {"name": "x"})
    assert idempotency.check("u1", "key-12345678", h) is None
    db.transact([idempotency.record_item("u1", "key-12345678", h, 201, {"exchangeId": "E1"})])
    assert idempotency.check("u1", "key-12345678", h) == (201, {"exchangeId": "E1"})
    with pytest.raises(ValidationError):
        idempotency.check("u1", "key-12345678", idempotency.request_hash("POST", "/exchanges", {"name": "y"}))
    with pytest.raises(AlreadyExists):
        db.transact([idempotency.record_item("u1", "key-12345678", h, 201, {})])


@pytest.mark.parametrize("bad", ["short", "has space here", "x" * 65, "bad#key!"])
def test_idempotency_key_format(bad):
    with pytest.raises(ValidationError):
        idempotency.validate_key(bad)


def test_batch_get_and_floats(table):
    db.batch_write(puts=[{"PK": f"T#{i}", "SK": "X", "price": 9.5} for i in range(30)])
    found = db.batch_get([(f"T#{i}", "X") for i in range(30)] + [("T#missing", "X")])
    assert len(found) == 30
    assert db.from_dynamo(found[("T#3", "X")])["price"] == 9.5
