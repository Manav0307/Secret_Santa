from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from santa import clock, db, keys
from tests.conftest import FIXED_NOW
from tests.helpers import (
    EXCHANGES,
    MEMBERSHIP,
    create_body,
    create_exchange,
    items,
    join,
    join_and_confirm,
    make_user,
    meta,
    profile,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def users(table):
    for u in ("org", "alice", "bob", "carol", "zed"):
        make_user(u)


# ---------------------------------------------------------------- create
def test_create_writes_everything_in_one_transaction(users):
    ex = create_exchange()
    m = meta(ex["id"])
    assert m["status"] == "REGISTRATION" and m["version"] == 1
    assert m["registrationDeadline"] == "2026-12-06T10:00:00Z"
    assert m["planningDeadline"] == "2026-12-10T10:00:00Z"
    assert m["GSI1PK"] == "USER#org" and m["GSI1SK"].startswith("ORG#")
    assert m["GSI2PK"] == "SCHED#REGISTRATION" and m["GSI2SK"].startswith("2026-12-06T10:00:00Z#")
    assert (m["joinedCount"], m["activeCount"]) == (1, 1)
    assert db.get(keys.invite_pk(ex["inviteCode"]), keys.INVITE)["exchangeId"] == ex["id"]
    assert db.get(keys.ex_pk(ex["id"]), keys.member_sk("org"))
    parts = items(ex["id"], "PART#")
    assert len(parts) == 1 and parts[0]["status"] == "active"
    assert [a["eventType"] for a in items(ex["id"], "AUDIT#")] == ["EXCHANGE_CREATED"]
    assert [e["eventType"] for e in items(ex["id"], "EVT#")] == ["SCHEDULE_SYNC"]
    p = profile("org")
    assert (p["organizedActive"], p["participatingActive"]) == (1, 1)
    assert ex["inviteUrl"].endswith(f"/join/{ex['inviteCode']}")
    assert len(ex["inviteCode"]) == 22


def test_create_without_participation(users):
    ex = create_exchange(organizerParticipates=False)
    assert ex["participantId"] is None
    assert items(ex["id"], "PART#") == []
    assert profile("org")["participatingActive"] == 0


def test_create_defaults_auto_start_and_consent(users):
    body = create_body()
    del body["schedule"]["drawAutoStartHours"]
    del body["consentWindowHours"]
    status, out, _ = EXCHANGES.call("POST", "/exchanges", "org", body)
    assert status == 201
    m = meta(out["id"])
    assert (m["drawAutoStartHours"], m["consentWindowHours"]) == (24, 24)


@pytest.mark.parametrize("override,field", [
    ({"registrationDurationHours": 10}, "schedule.registrationDurationHours"),
    ({"exchangeAt": "2026-12-11T00:00:00Z"}, "schedule.exchangeAt"),
    ({"maxParticipants": 2}, "maxParticipants"),
    ({"currency": "rupees"}, "currency"),
    ({"timezone": "Nowhere/City"}, "timezone"),
    ({"budgetMin": 2000}, ""),  # min > max
    ({"unexpected": 1}, "unexpected"),
])
def test_create_validation(users, override, field):
    status, body, _ = EXCHANGES.call("POST", "/exchanges", "org", create_body(**override))
    assert status == 400 and body["error"]["code"] == "VALIDATION_ERROR"
    assert field in [d["field"] for d in body["error"]["details"]]


def test_create_is_idempotent(users):
    headers = {"Idempotency-Key": "create-abc-123"}
    s1, b1, _ = EXCHANGES.call("POST", "/exchanges", "org", create_body(), headers=headers)
    s2, b2, _ = EXCHANGES.call("POST", "/exchanges", "org", create_body(), headers=headers)
    assert s1 == s2 == 201 and b1["id"] == b2["id"]
    assert profile("org")["organizedActive"] == 1
    s3, b3, _ = EXCHANGES.call("POST", "/exchanges", "org", create_body(name="Other"), headers=headers)
    assert s3 == 400


def test_organizer_limit(users):
    db.table().update_item(Key={"PK": "USER#org", "SK": "PROFILE"}, UpdateExpression="SET organizedActive = :n",
                           ExpressionAttributeValues={":n": 10})
    status, body, _ = EXCHANGES.call("POST", "/exchanges", "org", create_body())
    assert status == 409 and body["error"]["code"] == "USER_LIMIT_REACHED"
    assert profile("org")["organizedActive"] == 10


# ---------------------------------------------------------------- read
def test_get_is_viewer_specific(users):
    ex = create_exchange()
    s, org_view, headers = EXCHANGES.call("GET", f"/exchanges/{ex['id']}", "org")
    assert s == 200 and org_view["inviteCode"] == ex["inviteCode"] and headers["etag"] == '"1"'
    assert org_view["viewer"]["isOrganizer"] and org_view["viewer"]["can"]["edit"]

    join("alice", ex["inviteCode"])
    s, alice_view, _ = EXCHANGES.call("GET", f"/exchanges/{ex['id']}", "alice")
    assert s == 200 and "inviteCode" not in alice_view
    assert alice_view["viewer"]["participationStatus"] == "joined"
    assert alice_view["viewer"]["can"]["confirm"] and not alice_view["viewer"]["can"]["edit"]

    s, body, _ = EXCHANGES.call("GET", f"/exchanges/{ex['id']}", "zed")
    assert s == 404
    s, body, _ = EXCHANGES.call("GET", "/exchanges/does-not-exist", "zed")
    assert s == 404


# ---------------------------------------------------------------- patch
def patch(ex_id, body, version="1", user="org"):
    headers = {"If-Match": f'"{version}"'} if version is not None else {}
    return EXCHANGES.call("PATCH", f"/exchanges/{ex_id}", user, body, headers=headers)


def test_patch_requires_if_match_and_current_version(users):
    ex = create_exchange()
    s, body, _ = patch(ex["id"], {"name": "New"}, version=None)
    assert s == 400
    s, body, _ = patch(ex["id"], {"name": "New"}, version="7")
    assert s == 409 and body["error"]["code"] == "VERSION_CONFLICT"
    s, body, headers = patch(ex["id"], {"name": "New"})
    assert s == 200 and body["name"] == "New" and headers["etag"] == '"2"'
    assert [e["eventType"] for e in items(ex["id"], "EVT#")] == ["SCHEDULE_SYNC"]  # no new sync for a name


def test_patch_registration_moves_planning_and_syncs(users):
    ex = create_exchange()
    s, body, _ = patch(ex["id"], {"registrationDurationHours": 144})
    assert s == 200
    assert body["deadlines"]["registration"] == "2026-12-07T10:00:00Z"
    assert body["deadlines"]["planning"] == "2026-12-11T10:00:00Z"
    m = meta(ex["id"])
    assert m["GSI2SK"].startswith("2026-12-07T10:00:00Z#")
    types = sorted(e["eventType"] for e in items(ex["id"], "EVT#"))
    assert types == ["NOTIFY_ALL", "SCHEDULE_SYNC", "SCHEDULE_SYNC"]


def test_patch_registration_that_breaks_exchange_rule_needs_exchange_at(users):
    ex = create_exchange(exchangeAt="2026-12-13T10:00:00Z")
    s, body, _ = patch(ex["id"], {"registrationDurationHours": 144})
    assert s == 400 and body["error"]["details"][0]["field"] == "exchangeAt"
    s, body, _ = patch(ex["id"], {"registrationDurationHours": 144, "exchangeAt": "2026-12-20T10:00:00Z"})
    assert s == 200


def test_patch_after_deadline_is_deadline_passed(users):
    ex = create_exchange()
    clock.set_now(FIXED_NOW + timedelta(days=5, hours=1))  # after registrationDeadline
    s, body, _ = patch(ex["id"], {"registrationDurationHours": 200})
    assert s == 409 and body["error"]["code"] == "DEADLINE_PASSED"
    s, body, _ = patch(ex["id"], {"maxParticipants": 10})
    assert s == 409 and body["error"]["code"] == "DEADLINE_PASSED"
    s, body, _ = patch(ex["id"], {"name": "Still fine"})
    assert s == 200


def test_patch_registration_must_leave_margin(users):
    ex = create_exchange()
    s, body, _ = patch(ex["id"], {"registrationDurationHours": 24})  # deadline 12-02 10:00, fine
    assert s == 200
    clock.set_now(FIXED_NOW + timedelta(hours=23, minutes=30))
    s, body, _ = patch(ex["id"], {"registrationDurationHours": 24.2}, version="2")  # only 42 min ahead
    assert s == 400 and body["error"]["details"][0]["field"] == "registrationDurationHours"


def test_patch_max_participants_not_below_joined(users):
    ex = create_exchange()
    for u in ("alice", "bob", "carol"):
        join(u, ex["inviteCode"])
    s, body, _ = patch(ex["id"], {"maxParticipants": 3})
    assert s == 400
    s, body, _ = patch(ex["id"], {"maxParticipants": 4})
    assert s == 200


def test_patch_only_by_organizer(users):
    ex = create_exchange()
    join("alice", ex["inviteCode"])
    s, body, _ = patch(ex["id"], {"name": "Hacked"}, user="alice")
    assert s == 403


def test_parallel_patches_with_same_version_only_one_wins(users):
    ex = create_exchange()
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(lambda i: patch(ex["id"], {"name": f"Name {i}"})[0], range(5)))
    assert results.count(200) == 1 and results.count(409) == 4
    assert meta(ex["id"])["version"] == 2


# ---------------------------------------------------------------- cancel
def test_cancel(users):
    ex = create_exchange()
    s, body, _ = EXCHANGES.call("POST", f"/exchanges/{ex['id']}/cancel", "org", {"reason": "Plans changed"})
    assert s == 200 and body["status"] == "CANCELLED"
    m = meta(ex["id"])
    assert m["status"] == "CANCELLED" and m["terminalReason"] == "CANCELLED_BY_ORGANIZER"
    assert m["GSI2PK"] == "PURGE"
    assert "EXCHANGE_TERMINATED" in [e["eventType"] for e in items(ex["id"], "EVT#")]
    s, body, _ = EXCHANGES.call("POST", f"/exchanges/{ex['id']}/cancel", "org", {})
    assert s == 409


def test_cancel_finalized_requires_reason(users):
    ex = create_exchange()
    db.table().update_item(Key={"PK": keys.ex_pk(ex["id"]), "SK": "META"}, UpdateExpression="SET #s = :s",
                           ExpressionAttributeNames={"#s": "status"}, ExpressionAttributeValues={":s": "FINALIZED"})
    s, body, _ = EXCHANGES.call("POST", f"/exchanges/{ex['id']}/cancel", "org", {})
    assert s == 400
    s, body, _ = EXCHANGES.call("POST", f"/exchanges/{ex['id']}/cancel", "org", {"reason": "Emergency"})
    assert s == 200


# ---------------------------------------------------------------- participants
def test_participants_and_removal(users):
    ex = create_exchange()
    alice_pid = join_and_confirm("alice", ex)
    join("bob", ex["inviteCode"])
    s, body, _ = EXCHANGES.call("GET", f"/exchanges/{ex['id']}/participants", "bob")
    assert s == 200 and len(body["participants"]) == 3
    assert set(body["participants"][0]) == {"participantId", "displayName", "status", "isOrganizer", "isMe"}

    s, body, _ = EXCHANGES.call("DELETE", f"/exchanges/{ex['id']}/participants/{alice_pid}", "bob")
    assert s == 403
    s, body, _ = EXCHANGES.call("DELETE", f"/exchanges/{ex['id']}/participants/{alice_pid}", "org")
    assert s == 200 and body["status"] == "removed"
    m = meta(ex["id"])
    assert (m["joinedCount"], m["activeCount"]) == (2, 1)
    assert profile("alice")["participatingActive"] == 0

    s, body, _ = join("alice", ex["inviteCode"])
    assert s == 403 and body["error"]["code"] == "REMOVED_BY_ORGANIZER"
    org_pid = ex["participantId"]
    s, body, _ = EXCHANGES.call("DELETE", f"/exchanges/{ex['id']}/participants/{org_pid}", "org")
    assert s == 403


# ---------------------------------------------------------------- invite rotation
def test_rotate_invite(users):
    ex = create_exchange()
    s, body, _ = EXCHANGES.call("POST", f"/exchanges/{ex['id']}/invite/rotate", "org")
    assert s == 200 and body["inviteCode"] != ex["inviteCode"]
    s, _, _ = MEMBERSHIP.call("GET", f"/invites/{ex['inviteCode']}", "alice")
    assert s == 404
    s, _, _ = join("alice", body["inviteCode"])
    assert s == 201
    for _ in range(9):
        assert EXCHANGES.call("POST", f"/exchanges/{ex['id']}/invite/rotate", "org")[0] == 200
    s, body, _ = EXCHANGES.call("POST", f"/exchanges/{ex['id']}/invite/rotate", "org")
    assert s == 429 and body["error"]["code"] == "RATE_LIMITED"


# ---------------------------------------------------------------- audit
def test_audit_trail_paginates_and_is_organizer_only(users):
    ex = create_exchange()
    join_and_confirm("alice", ex)
    s, page1, _ = EXCHANGES.call("GET", f"/exchanges/{ex['id']}/audit", "org", query={"limit": "2"})
    assert s == 200 and len(page1["items"]) == 2 and page1["nextCursor"]
    assert page1["items"][0]["actorName"] == "Alice"
    s, page2, _ = EXCHANGES.call("GET", f"/exchanges/{ex['id']}/audit", "org",
                                 query={"limit": "2", "cursor": page1["nextCursor"]})
    assert s == 200 and len(page2["items"]) == 1 and page2["nextCursor"] is None
    s, _, _ = EXCHANGES.call("GET", f"/exchanges/{ex['id']}/audit", "org", query={"cursor": "forged.cursor"})
    assert s == 400
    s, _, _ = EXCHANGES.call("GET", f"/exchanges/{ex['id']}/audit", "alice")
    assert s == 403
