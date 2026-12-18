import pytest

from santa import db, keys
from tests.helpers import RESTRICTIONS, WISHLIST, create_exchange, items, join_and_confirm, make_user

pytestmark = pytest.mark.integration


@pytest.fixture
def group(table):
    for u in ("org", "alice", "bob", "carol", "dave", "zed"):
        make_user(u)
    ex = create_exchange()
    pids = {"org": ex["participantId"]}
    for u in ("alice", "bob", "carol", "dave"):
        pids[u] = join_and_confirm(u, ex)
    return ex, pids


def add(ex, user, other_pid, direction="NOT_GIVE_TO"):
    return RESTRICTIONS.call("POST", f"/exchanges/{ex['id']}/restrictions", user,
                             {"otherParticipantId": other_pid, "direction": direction})


def test_direction_maps_to_giver_and_recipient(group):
    ex, p = group
    s, body, _ = add(ex, "alice", p["bob"], "NOT_RECEIVE_FROM")
    assert s == 201 and body["otherDisplayName"] == "Bob"
    stored = db.get(keys.ex_pk(ex["id"]), keys.restr_sk(p["alice"], p["bob"], p["alice"]))
    assert (stored["giverPid"], stored["recipientPid"]) == (p["bob"], p["alice"])
    s, body, _ = add(ex, "alice", p["bob"], "NOT_GIVE_TO")
    assert s == 201
    assert db.get(keys.ex_pk(ex["id"]), keys.restr_sk(p["alice"], p["alice"], p["bob"]))


def test_only_my_own_restrictions_are_visible(group):
    ex, p = group
    add(ex, "alice", p["bob"])
    s, body, _ = RESTRICTIONS.call("GET", f"/exchanges/{ex['id']}/restrictions", "bob")
    assert s == 200 and body["restrictions"] == []
    s, body, _ = RESTRICTIONS.call("GET", f"/exchanges/{ex['id']}/restrictions", "alice")
    assert len(body["restrictions"]) == 1


def test_limit_delete_and_readd(group):
    ex, p = group
    created = [add(ex, "alice", p[u])[1] for u in ("bob", "carol", "dave")]
    s, body, _ = add(ex, "alice", p["org"])
    assert s == 409 and body["error"]["code"] == "RESTRICTION_LIMIT"
    rid = created[0]["restrictionId"]
    s, body, _ = RESTRICTIONS.call("DELETE", f"/exchanges/{ex['id']}/restrictions/{rid}", "alice")
    assert s == 200
    s, body, _ = add(ex, "alice", p["org"])
    assert s == 201
    part = db.get(keys.ex_pk(ex["id"]), keys.part_sk(p["alice"]))
    assert part["restrictionCount"] == 3


def test_duplicate_self_and_outsider(group):
    ex, p = group
    add(ex, "alice", p["bob"])
    s, body, _ = add(ex, "alice", p["bob"])
    assert s == 409 and body["error"]["code"] == "ALREADY_EXISTS"
    s, body, _ = add(ex, "alice", p["alice"])
    assert s == 400
    s, body, _ = add(ex, "alice", "01NOTAPARTICIPANT")
    assert s == 400
    assert db.get(keys.ex_pk(ex["id"]), keys.part_sk(p["alice"]))["restrictionCount"] == 1


def test_cannot_delete_someone_elses_restriction(group):
    ex, p = group
    _, created, _ = add(ex, "alice", p["bob"])
    s, body, _ = RESTRICTIONS.call("DELETE", f"/exchanges/{ex['id']}/restrictions/{created['restrictionId']}",
                                   "carol")
    assert s == 404
    s, body, _ = RESTRICTIONS.call("DELETE", f"/exchanges/{ex['id']}/restrictions/!!garbage", "alice")
    assert s == 404
    assert len(items(ex["id"], "RESTR#")) == 1


def test_hall_warning(group):
    ex, p = group
    # dave refuses to give to alice: still fine for everyone
    _, b0, _ = add(ex, "dave", p["alice"], "NOT_GIVE_TO")
    assert b0["warnings"] == []
    # alice refuses to receive from org and bob: carol can still give to her
    _, b1, _ = add(ex, "alice", p["org"], "NOT_RECEIVE_FROM")
    _, b2, _ = add(ex, "alice", p["bob"], "NOT_RECEIVE_FROM")
    assert b1["warnings"] == b2["warnings"] == []
    # ...and carol: now nobody can give to alice. Only alice is warned; no names are revealed.
    _, b3, _ = add(ex, "alice", p["carol"], "NOT_RECEIVE_FROM")
    assert b3["warnings"] == ["This may make the draw impossible."]


def test_restriction_audit_has_no_actor(group):
    ex, p = group
    add(ex, "alice", p["bob"])
    audits = [a for a in items(ex["id"], "AUDIT#") if a["eventType"] == "RESTRICTION_ADDED"]
    assert len(audits) == 1 and "actorUserId" not in audits[0] and audits[0]["metadata"] == {}


# ---------------------------------------------------------------- wishlist
def test_wishlist_put_get(group):
    ex, _ = group
    body = {"note": "Size M", "items": [{"title": "Aeropress", "url": "https://example.com/a",
                                         "estimatedPrice": 900, "priority": 1}]}
    s, out, _ = WISHLIST.call("PUT", f"/exchanges/{ex['id']}/wishlist", "alice", body)
    assert s == 200 and out["items"][0]["id"] and out["items"][0]["estimatedPrice"] == 900
    s, out, _ = WISHLIST.call("GET", f"/exchanges/{ex['id']}/wishlist", "alice")
    assert out["note"] == "Size M" and out["items"][0]["title"] == "Aeropress"
    s, out, _ = WISHLIST.call("GET", f"/exchanges/{ex['id']}/wishlist", "bob")
    assert out["items"] == []


@pytest.mark.parametrize("body", [
    {"items": [{"title": "x", "url": "http://insecure.example"}]},
    {"items": [{"title": "x", "url": "javascript:alert(1)"}]},
    {"items": [{"title": "t" * 121}]},
    {"items": [{"title": f"item {i}"} for i in range(26)]},
    {"note": "n" * 1001},
    {"items": [{"title": "x", "html": "<b>"}]},
])
def test_wishlist_validation(group, body):
    ex, _ = group
    s, out, _ = WISHLIST.call("PUT", f"/exchanges/{ex['id']}/wishlist", "alice", body)
    assert s == 400


def test_wishlist_only_for_participants(group, table):
    ex = create_exchange(organizer="zed", organizerParticipates=False)
    s, _, _ = WISHLIST.call("PUT", f"/exchanges/{ex['id']}/wishlist", "zed", {"items": []})
    assert s == 403
    s, _, _ = WISHLIST.call("PUT", f"/exchanges/{ex['id']}/wishlist", "alice", {"items": []})
    assert s == 404
