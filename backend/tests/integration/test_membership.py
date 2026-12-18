from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from santa import clock, db, keys
from tests.conftest import FIXED_NOW
from tests.helpers import (
    MEMBERSHIP,
    RESTRICTIONS,
    WISHLIST,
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
    for u in ("org", "alice", "bob", "carol"):
        make_user(u)


def test_preview(users):
    ex = create_exchange()
    s, body, _ = MEMBERSHIP.call("GET", f"/invites/{ex['inviteCode']}", "alice")
    assert s == 200 and body["canJoin"] and body["name"] == "Office Party"
    assert body["organizerName"] == "Org" and body["participantCount"] == 1
    join("alice", ex["inviteCode"])
    s, body, _ = MEMBERSHIP.call("GET", f"/invites/{ex['inviteCode']}", "alice")
    assert not body["canJoin"] and body["cannotJoinReason"] == "ALREADY_MEMBER"
    s, _, _ = MEMBERSHIP.call("GET", "/invites/short", "alice")
    assert s == 404


def test_join_confirm_counts(users):
    ex = create_exchange()
    s, body, _ = join("alice", ex["inviteCode"])
    assert s == 201 and body["status"] == "joined"
    m = meta(ex["id"])
    assert (m["joinedCount"], m["activeCount"]) == (2, 1)
    assert profile("alice")["participatingActive"] == 1
    part = db.get(keys.ex_pk(ex["id"]), keys.part_sk(body["participantId"]))
    assert part["GSI1PK"] == "USER#alice" and part["displayName"] == "Alice"

    s, body, _ = MEMBERSHIP.call("POST", f"/exchanges/{ex['id']}/confirm", "alice")
    assert s == 200 and body["status"] == "active"
    assert meta(ex["id"])["activeCount"] == 2
    s, body, _ = MEMBERSHIP.call("POST", f"/exchanges/{ex['id']}/confirm", "alice")  # idempotent
    assert s == 200 and meta(ex["id"])["activeCount"] == 2


def test_duplicate_join_is_409(users):
    ex = create_exchange()
    join("alice", ex["inviteCode"])
    s, body, _ = join("alice", ex["inviteCode"])
    assert s == 409 and body["error"]["code"] == "ALREADY_MEMBER"


def test_withdraw_and_rejoin_keeps_wishlist_and_restrictions(users):
    ex = create_exchange()
    alice = join_and_confirm("alice", ex)
    bob = join_and_confirm("bob", ex)
    WISHLIST.call("PUT", f"/exchanges/{ex['id']}/wishlist", "alice", {"items": [{"title": "Socks"}]})
    s, _, _ = RESTRICTIONS.call("POST", f"/exchanges/{ex['id']}/restrictions", "alice",
                                {"otherParticipantId": bob, "direction": "NOT_GIVE_TO"})
    assert s == 201

    s, body, _ = MEMBERSHIP.call("POST", f"/exchanges/{ex['id']}/withdraw", "alice", {"reason": "busy"})
    assert s == 200 and body["status"] == "withdrawn"
    m = meta(ex["id"])
    assert (m["joinedCount"], m["activeCount"], m["withdrawnCount"]) == (2, 2, 1)
    assert profile("alice")["participatingActive"] == 0

    s, body, _ = join("alice", ex["inviteCode"])
    assert s == 200 and body["rejoined"] and body["participantId"] == alice
    m = meta(ex["id"])
    assert (m["joinedCount"], m["withdrawnCount"]) == (3, 0)
    assert profile("alice")["participatingActive"] == 1
    s, wl, _ = WISHLIST.call("GET", f"/exchanges/{ex['id']}/wishlist", "alice")
    assert wl["items"][0]["title"] == "Socks"
    s, rs, _ = RESTRICTIONS.call("GET", f"/exchanges/{ex['id']}/restrictions", "alice")
    assert len(rs["restrictions"]) == 1


def test_withdraw_unconfirmed_participant(users):
    ex = create_exchange()
    join("alice", ex["inviteCode"])
    s, body, _ = MEMBERSHIP.call("POST", f"/exchanges/{ex['id']}/withdraw", "alice")
    assert s == 200
    m = meta(ex["id"])
    assert (m["joinedCount"], m["activeCount"], m["withdrawnCount"]) == (1, 1, 1)


def test_withdraw_after_the_draw_is_locked_is_invalid_phase(users):
    ex = create_exchange()
    join_and_confirm("alice", ex)
    db.table().update_item(Key={"PK": keys.ex_pk(ex["id"]), "SK": "META"}, UpdateExpression="SET #s = :s",
                           ExpressionAttributeNames={"#s": "status"}, ExpressionAttributeValues={":s": "FINALIZED"})
    s, body, _ = MEMBERSHIP.call("POST", f"/exchanges/{ex['id']}/withdraw", "alice")
    assert s == 409 and body["error"]["code"] == "INVALID_PHASE"


def test_registration_closes_at_deadline_even_before_scheduler(users):
    ex = create_exchange()
    join("alice", ex["inviteCode"])
    clock.set_now(FIXED_NOW + timedelta(days=5, seconds=1))
    s, body, _ = join("bob", ex["inviteCode"])
    assert s == 410 and body["error"]["code"] == "INVITE_EXPIRED"
    s, body, _ = MEMBERSHIP.call("POST", f"/exchanges/{ex['id']}/confirm", "alice")
    assert s == 409 and body["error"]["code"] == "INVALID_PHASE"
    s, body, _ = MEMBERSHIP.call("POST", f"/exchanges/{ex['id']}/withdraw", "alice")
    assert s == 409


def test_participating_limit(users):
    ex = create_exchange()
    db.table().update_item(Key={"PK": "USER#alice", "SK": "PROFILE"},
                           UpdateExpression="SET participatingActive = :n", ExpressionAttributeValues={":n": 25})
    s, body, _ = join("alice", ex["inviteCode"])
    assert s == 409 and body["error"]["code"] == "USER_LIMIT_REACHED"
    assert db.get(keys.ex_pk(ex["id"]), keys.member_sk("alice")) is None


def test_full_exchange(users):
    ex = create_exchange(maxParticipants=3)
    join("alice", ex["inviteCode"])
    join("bob", ex["inviteCode"])
    s, body, _ = join("carol", ex["inviteCode"])
    assert s == 409 and body["error"]["code"] == "EXCHANGE_FULL"


def test_parallel_joins_never_exceed_max_participants(table):
    make_user("org")
    ex = create_exchange(maxParticipants=50)  # organizer already takes 1 place
    users = [f"user{i:02d}" for i in range(60)]
    for u in users:
        make_user(u)
    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(lambda u: join(u, ex["inviteCode"]), users))
    codes = [s for s, _, _ in results]
    errors = {b["error"]["code"] for s, b, _ in results if s != 201}
    assert codes.count(201) == 49
    assert errors == {"EXCHANGE_FULL"}
    m = meta(ex["id"])
    assert m["joinedCount"] == 50
    assert len(items(ex["id"], "PART#")) == 50
