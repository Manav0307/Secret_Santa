"""Smoke test of prod (Phase 7 task 7.7): health, sign-up, create, join, wishlist, cancel.

Real durations in prod, so it doesn't wait for any phase: it creates one exchange and cancels it.
Two smoke users (prod-smoke-1/2@example.com) are created in the prod pool with no email sent;
their passwords go only to scripts/.test-users.json (gitignored). They sign in with SRP through
the web client, like the frontend. example.com addresses never receive email (SES sandbox).

Usage:  python scripts/smoke_prod.py --yes-prod
"""

import argparse
import json
import sys
import time
import urllib.request
from datetime import UTC, datetime, timedelta

import smoke_phase2
from _common import guard_stage, load_test_users, save_test_users, session, stack_outputs
from _srp import id_token
from create_test_user import create
from smoke_phase2 import Client, check

STAGE = "prod"
USERS = ["prod-smoke-1@example.com", "prod-smoke-2@example.com"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--yes-prod", action="store_true")
    args = parser.parse_args()
    guard_stage(STAGE, args.yes_prod)
    started = time.time()
    sess = session()
    out = stack_outputs(sess, STAGE)
    if not out["ApiUrl"].startswith("https://"):
        sys.exit("unexpected API URL")

    print("Health (no auth)")
    with urllib.request.urlopen(out["ApiUrl"] + "/health", timeout=10) as resp:  # noqa: S310 (https checked)
        body = json.loads(resp.read())
    check("GET /health", body == {"status": "ok", "stage": "prod"}, body)

    print("Sign-up (admin-created, confirmed; no email) and SRP sign-in")
    users = load_test_users()
    try:
        for i, email in enumerate(USERS, 1):
            if email not in users:
                create(sess, out, out["TableName"], email, f"Prod Smoke {i}", users)
    finally:
        save_test_users(users)
    cognito = sess.client("cognito-idp")
    org, member = (Client(out["ApiUrl"], id_token(cognito, out["UserPoolId"], out["WebClientId"], e, users[e]))
                   for e in USERS)
    s, me, _ = org("GET", "/me")
    check("GET /me", s == 200 and me.get("email") == USERS[0], s)
    s, _, _ = Client(out["ApiUrl"], "not-a-token")("GET", "/me")
    check("bad token -> 401", s == 401, s)

    print("Create, join, wishlist, cancel")
    exchange_at = (datetime.now(UTC) + timedelta(days=8)).strftime("%Y-%m-%dT%H:%M:%SZ")
    s, ex, _ = org("POST", "/exchanges", {
        "name": "Prod smoke test", "budgetMin": 500, "budgetMax": 1000, "currency": "INR",
        "timezone": "Asia/Kolkata", "maxParticipants": 10,
        "schedule": {"registrationDurationHours": 48, "planningDurationHours": 48, "exchangeAt": exchange_at}})
    check("create exchange", s == 201, ex)
    x = ex.get("id")
    s, joined, _ = member("POST", f"/invites/{ex.get('inviteCode')}/join")
    check("join", s == 201, joined)
    check("confirm", member("POST", f"/exchanges/{x}/confirm")[0] == 200)
    s, _, _ = member("PUT", f"/exchanges/{x}/wishlist", {"note": "smoke", "items": []})
    check("wishlist", s in (200, 201), s)
    check("organizer sees 2 active", org("GET", f"/exchanges/{x}")[1].get("counts", {}).get("active") == 2)
    check("cancel", org("POST", f"/exchanges/{x}/cancel", {"reason": "prod smoke test"})[0] == 200)
    time.sleep(5)
    check("status CANCELLED", org("GET", f"/exchanges/{x}")[1].get("status") == "CANCELLED")

    failures = smoke_phase2.failures
    print(f"\n{'ALL CHECKS PASSED' if failures == 0 else f'{failures} CHECK(S) FAILED'} "
          f"in {int(time.time() - started)} s")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
