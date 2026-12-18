"""Live smoke test of the Phase 2 API on the dev stack (registration flow end to end).

Needs test users test1..test5@example.com (create them with create_test_user.py --count 5).
Usage:  python scripts/smoke_phase2.py
Creates two exchanges (one is cancelled at the end; the other stays in REGISTRATION and closes
by itself after ~3 minutes).
"""

import json
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta

from _common import load_test_users, session, stack_outputs

USERS = [f"test{i}@example.com" for i in range(1, 6)]


def token_for(sess, client_id: str, email: str, password: str) -> str:
    resp = sess.client("cognito-idp").initiate_auth(
        ClientId=client_id, AuthFlow="USER_PASSWORD_AUTH",
        AuthParameters={"USERNAME": email, "PASSWORD": password})
    return resp["AuthenticationResult"]["IdToken"]


class Client:
    def __init__(self, base: str, token: str):
        self.base, self.token = base, token

    def __call__(self, method: str, path: str, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        if not self.base.startswith("https://"):
            raise ValueError("API URL must be https")
        req = urllib.request.Request(self.base + path, data=data, method=method)  # noqa: S310
        req.add_header("Authorization", f"Bearer {self.token}")
        req.add_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 (our own API URL)
                return r.status, json.loads(r.read() or b"{}"), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}"), dict(e.headers)


failures = 0


def check(label: str, ok: bool, detail=None) -> None:
    global failures
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + ("" if ok else f"  -> {detail}"))
    failures += 0 if ok else 1


def main() -> None:
    sess = session()
    out = stack_outputs(sess, "dev")
    passwords = load_test_users()
    missing = [u for u in USERS if u not in passwords]
    if missing:
        sys.exit(f"Missing test users {missing}; run: python scripts/create_test_user.py --count 5")
    api = {u: Client(out["ApiUrl"], token_for(sess, out["CliTestsClientId"], u, passwords[u])) for u in USERS}
    org, alice, bob, carol, dave = (api[u] for u in USERS)

    print("Create exchange (dev minute-level schedule)")
    exchange_at = (datetime.now(UTC) + timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    body = {"name": "Smoke test exchange", "budgetMin": 500, "budgetMax": 1000, "currency": "INR",
            "timezone": "Asia/Kolkata", "maxParticipants": 10, "consentWindowHours": 0.05,
            "schedule": {"registrationDurationHours": 0.05, "planningDurationHours": 0.2,
                         "exchangeAt": exchange_at, "drawAutoStartHours": 0}}
    s, ex, h = org("POST", "/exchanges", body, {"Idempotency-Key": f"smoke-{datetime.now(UTC):%H%M%S%f}"})
    check("POST /exchanges -> 201", s == 201, ex)
    x, code = ex["id"], ex["inviteCode"]
    print(f"  exchange {x}, warnings: {len(ex.get('warnings', []))}")

    print("Join / confirm")
    pids = {}
    for name, c in (("alice", alice), ("bob", bob), ("carol", carol)):
        s, b, _ = c("POST", f"/invites/{code}/join")
        check(f"{name} joins -> 201", s == 201, b)
        pids[name] = b.get("participantId")
        s, b, _ = c("POST", f"/exchanges/{x}/confirm")
        check(f"{name} confirms -> active", s == 200 and b.get("status") == "active", b)
    s, b, _ = alice("POST", f"/invites/{code}/join")
    check("duplicate join -> 409 ALREADY_MEMBER", s == 409 and b["error"]["code"] == "ALREADY_MEMBER", b)
    s, b, _ = dave("GET", f"/exchanges/{x}")
    check("non-member GET exchange -> 404", s == 404, b)

    print("Wishlist / restrictions")
    s, b, _ = alice("PUT", f"/exchanges/{x}/wishlist", {"note": "Coffee lover", "items": [
        {"title": "Aeropress", "url": "https://example.com/aeropress", "estimatedPrice": 900}]})
    check("PUT wishlist -> 200", s == 200 and len(b.get("items", [])) == 1, b)
    s, b, _ = alice("POST", f"/exchanges/{x}/restrictions",
                    {"otherParticipantId": pids["bob"], "direction": "NOT_GIVE_TO"})
    check("add restriction -> 201", s == 201, b)
    s, b, _ = bob("GET", f"/exchanges/{x}/restrictions")
    check("bob can't see alice's restriction", s == 200 and b["restrictions"] == [], b)

    print("Withdraw / rejoin")
    s, b, _ = bob("POST", f"/exchanges/{x}/withdraw", {})
    check("bob withdraws", s == 200 and b.get("status") == "withdrawn", b)
    s, b, _ = bob("POST", f"/invites/{code}/join")
    check("bob rejoins with the same participant id", s == 200 and b.get("participantId") == pids["bob"], b)

    print("Organizer actions")
    s, view, h = org("GET", f"/exchanges/{x}")
    etag = {k.lower(): v for k, v in h.items()}.get("etag")
    check("GET as organizer has inviteCode + ETag", s == 200 and "inviteCode" in view and etag, view)
    s, b, _ = org("PATCH", f"/exchanges/{x}", {"name": "Smoke test (renamed)"}, {"If-Match": etag})
    check("PATCH with If-Match -> 200", s == 200 and b.get("name") == "Smoke test (renamed)", b)
    s, b, _ = org("PATCH", f"/exchanges/{x}", {"name": "stale"}, {"If-Match": etag})
    check("PATCH with stale If-Match -> 409", s == 409 and b["error"]["code"] == "VERSION_CONFLICT", b)
    s, b, _ = alice("PATCH", f"/exchanges/{x}", {"name": "hack"}, {"If-Match": '"99"'})
    check("PATCH by participant -> 403", s == 403, b)
    s, b, _ = org("POST", f"/exchanges/{x}/invite/rotate")
    check("rotate invite", s == 200 and b.get("inviteCode") != code, b)
    s, b, _ = dave("GET", f"/invites/{code}")
    check("old invite code -> 404", s == 404, b)
    s, b, _ = org("GET", f"/exchanges/{x}/participants")
    check("participants list (4 counted)", s == 200 and len(b.get("participants", [])) == 4, b)
    s, b, _ = org("GET", f"/exchanges/{x}/audit?limit=5")
    check("audit trail, paginated", s == 200 and len(b.get("items", [])) == 5 and b.get("nextCursor"), b)
    s, b, _ = alice("GET", f"/exchanges/{x}/audit")
    check("audit as participant -> 403", s == 403, b)
    s, b, _ = org("GET", "/me/exchanges")
    check("GET /me/exchanges includes it", s == 200 and any(e["id"] == x for e in b.get("items", [])), b)

    print("Cancel a second exchange")
    s, ex2, _ = org("POST", "/exchanges", {**body, "name": "Smoke test (to cancel)"})
    s, b, _ = org("POST", f"/exchanges/{ex2['id']}/cancel", {"reason": "smoke test"})
    check("cancel -> CANCELLED", s == 200 and b.get("status") == "CANCELLED", b)

    print(f"\n{'ALL CHECKS PASSED' if failures == 0 else f'{failures} CHECK(S) FAILED'}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
