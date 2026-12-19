import pytest

from santa import db, keys
from tests.helpers import (
    EXCHANGES,
    ME,
    MEMBERSHIP,
    RESTRICTIONS,
    WISHLIST,
    create_exchange,
    join,
    join_and_confirm,
    make_user,
    meta,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def users(table):
    for u in ("org", "alice", "bob", "zed"):
        make_user(u)


def test_my_exchanges_lists_each_exchange_once(users):
    ex1 = create_exchange()                                  # org organizes and takes part
    ex2 = create_exchange(organizer="alice", name="Alice's")  # org joins as a participant
    join("org", ex2["inviteCode"])
    s, body, _ = ME.call("GET", "/me/exchanges", "org")
    assert s == 200
    by_id = {e["id"]: e for e in body["items"]}
    assert set(by_id) == {ex1["id"], ex2["id"]}
    assert by_id[ex1["id"]]["role"] == "organizer" and by_id[ex1["id"]]["participationStatus"] == "active"
    assert by_id[ex2["id"]]["role"] == "participant" and by_id[ex2["id"]]["participationStatus"] == "joined"


def test_my_exchanges_include_budget_and_terminal_reason(users):
    live = create_exchange(name="Live")
    ended = create_exchange(name="Ended")
    s, _, _ = EXCHANGES.call("POST", f"/exchanges/{ended['id']}/cancel", "org", {"reason": "Plans changed"})
    assert s == 200
    s, body, _ = ME.call("GET", "/me/exchanges", "org")
    assert s == 200
    by_id = {e["id"]: e for e in body["items"]}
    assert by_id[live["id"]]["budget"] == {"min": 500, "max": 1000, "currency": "INR"}
    assert by_id[live["id"]]["terminalReason"] is None
    assert by_id[ended["id"]]["status"] == "CANCELLED"
    assert by_id[ended["id"]]["terminalReason"] == "CANCELLED_BY_ORGANIZER"


def test_my_exchanges_pagination(users):
    for i in range(3):
        create_exchange(organizerParticipates=False, name=f"Ex {i}")
    s, page1, _ = ME.call("GET", "/me/exchanges", "org", query={"limit": "2"})
    assert len(page1["items"]) == 2 and page1["nextCursor"]
    s, page2, _ = ME.call("GET", "/me/exchanges", "org", query={"limit": "2", "cursor": page1["nextCursor"]})
    assert len(page2["items"]) == 1
    s, _, _ = ME.call("GET", "/me/exchanges", "alice", query={"cursor": page1["nextCursor"]})
    assert s == 400  # someone else's cursor


def test_display_name_propagates_to_live_exchanges_only(users):
    live = create_exchange()
    ended = create_exchange(name="Ended")
    EXCHANGES.call("POST", f"/exchanges/{ended['id']}/cancel", "org", {})
    s, _, _ = ME.call("PATCH", "/me", "org", {"displayName": "Santa Org"})
    assert s == 200
    assert db.get(keys.ex_pk(live["id"]), keys.part_sk(live["participantId"]))["displayName"] == "Santa Org"
    assert meta(live["id"])["organizerName"] == "Santa Org"
    assert db.get(keys.ex_pk(ended["id"]), keys.part_sk(ended["participantId"]))["displayName"] == "Org"


def test_every_exchange_route_is_404_for_non_members(users):
    ex = create_exchange()
    alice = join_and_confirm("alice", ex)
    x = ex["id"]
    calls = [
        (EXCHANGES, "GET", f"/exchanges/{x}", None),
        (EXCHANGES, "PATCH", f"/exchanges/{x}", {"name": "n"}),
        (EXCHANGES, "POST", f"/exchanges/{x}/cancel", {}),
        (EXCHANGES, "GET", f"/exchanges/{x}/participants", None),
        (EXCHANGES, "DELETE", f"/exchanges/{x}/participants/{alice}", None),
        (EXCHANGES, "POST", f"/exchanges/{x}/invite/rotate", None),
        (EXCHANGES, "GET", f"/exchanges/{x}/audit", None),
        (MEMBERSHIP, "POST", f"/exchanges/{x}/confirm", None),
        (MEMBERSHIP, "POST", f"/exchanges/{x}/withdraw", {}),
        (WISHLIST, "GET", f"/exchanges/{x}/wishlist", None),
        (WISHLIST, "PUT", f"/exchanges/{x}/wishlist", {"items": []}),
        (RESTRICTIONS, "GET", f"/exchanges/{x}/restrictions", None),
        (RESTRICTIONS, "POST", f"/exchanges/{x}/restrictions", {"otherParticipantId": alice,
                                                                "direction": "NOT_GIVE_TO"}),
        (RESTRICTIONS, "DELETE", f"/exchanges/{x}/restrictions/abc", None),
    ]
    for api, method, path, body in calls:
        status, out, _ = api.call(method, path, "zed", body, headers={"If-Match": '"1"'})
        assert status == 404, (method, path, out)


def test_organizer_only_routes_are_403_for_participants(users):
    ex = create_exchange()
    join_and_confirm("alice", ex)
    x = ex["id"]
    for method, path, body in [("PATCH", f"/exchanges/{x}", {"name": "n"}),
                               ("POST", f"/exchanges/{x}/cancel", {}),
                               ("POST", f"/exchanges/{x}/invite/rotate", None),
                               ("GET", f"/exchanges/{x}/audit", None)]:
        status, out, _ = EXCHANGES.call(method, path, "alice", body, headers={"If-Match": '"1"'})
        assert status == 403, (method, path, out)
