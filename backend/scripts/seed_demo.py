"""Demo dataset on dev: 6 demo users and one exchange in each phase (Phase 7 task 7.6).

Creates (in well under a minute; the last three move on by themselves within ~5 minutes):
  * "Demo: Office party"      REGISTRATION  - people joined, some confirmed, wishlists
  * "Demo: Family"            DRAW_READY    - a provisional draw (auto-start 1 min into planning)
  * "Demo: Friends"           RESOLUTION_PENDING - demo1 refuses to give to anyone, so the draw
                              waits for demo1's consent (24 h window)
  * "Demo: Team"              FINALIZED     - shortest planning phase, then auto-finalized

Users demo1..demo6@example.com (demo1 organizes everything). Their passwords are stored only in
scripts/.test-users.json (gitignored), so you can sign in as them with get_token.py.

Usage:  python scripts/seed_demo.py [--wait] [--cleanup] [--check]
  --wait     poll until every exchange reached its phase
  --check    only print the status of the existing demo exchanges (creates nothing)
  --cleanup  cancel demo1's running demo exchanges first (they count toward demo1's limit)
"""

import argparse
import sys
import time
from datetime import UTC, datetime, timedelta

from _common import load_test_users, save_test_users, session, stack_outputs
from create_test_user import create
from smoke_phase2 import Client, token_for

STAGE = "dev"
USERS = [f"demo{i}@example.com" for i in range(1, 7)]
WISHES = ["Books, mostly sci-fi", "Board games or puzzles", "Anything chocolate", "Plants (hard to kill ones)",
          "Coffee beans", "Warm socks"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--wait", action="store_true")
    parser.add_argument("--cleanup", action="store_true")
    parser.add_argument("--check", action="store_true", help="only report the current demo exchanges")
    args = parser.parse_args()
    started = time.time()
    sess = session()
    out = stack_outputs(sess, STAGE)
    users = load_test_users()
    try:
        for i, email in enumerate(USERS, 1):
            if email not in users:
                create(sess, out, out["TableName"], email, f"Demo {i}", users)
    finally:
        save_test_users(users)
    c = {e: Client(out["ApiUrl"], token_for(sess, out["CliTestsClientId"], e, users[e])) for e in USERS}
    org = c[USERS[0]]

    if args.check:
        want = {"Demo: Office party": "REGISTRATION", "Demo: Family": "DRAW_READY",
                "Demo: Friends": "RESOLUTION_PENDING", "Demo: Team": "FINALIZED"}
        for ex in org("GET", "/me/exchanges?limit=50")[1].get("items", []):
            if ex.get("name") in want and ex.get("status") not in ("CANCELLED", "COMPLETED", "DISMISSED"):
                mark = "ok" if ex["status"] == want[ex["name"]] else f"expected {want[ex['name']]}"
                print(f"  {ex['name']:<22} {ex['status']:<20} {mark}")
        return

    if args.cleanup:
        mine = org("GET", "/me/exchanges?limit=50")[1].get("items", [])
        for ex in mine:
            if ex.get("role") == "organizer" and ex.get("name", "").startswith("Demo:") \
                    and ex.get("status") not in ("CANCELLED", "COMPLETED", "DISMISSED"):
                org("POST", f"/exchanges/{ex['id']}/cancel", {"reason": "demo reset"})
                print(f"cancelled {ex['name']}")

    in_week = (datetime.now(UTC) + timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")

    def exchange(name: str, reg_h: float, plan_h: float, auto_h: float = 0, consent_h: float = 1 / 60) -> dict:
        s, ex, _ = org("POST", "/exchanges", {
            "name": name, "description": "Seeded demo exchange", "budgetMin": 500, "budgetMax": 1500,
            "currency": "INR", "timezone": "Asia/Kolkata", "maxParticipants": 20, "consentWindowHours": consent_h,
            "schedule": {"registrationDurationHours": reg_h, "planningDurationHours": plan_h,
                         "exchangeAt": in_week, "drawAutoStartHours": auto_h}})
        if s != 201:
            sys.exit(f"create '{name}' failed: {s} {ex}")
        return {**ex, "name": name}

    def join(ex: dict, members: list[str], confirm: bool = True) -> dict[str, str]:
        pids = {}
        for e in members:
            pids[e] = c[e]("POST", f"/invites/{ex['inviteCode']}/join")[1].get("participantId")
            if confirm:
                c[e]("POST", f"/exchanges/{ex['id']}/confirm")
            c[e]("PUT", f"/exchanges/{ex['id']}/wishlist", {"note": WISHES[USERS.index(e)], "items": []})
        org("PUT", f"/exchanges/{ex['id']}/wishlist", {"note": WISHES[0], "items": []})
        return pids

    two_min, day2 = 2 / 60, 48
    office = exchange("Demo: Office party", reg_h=day2, plan_h=day2)
    join(office, USERS[1:3])
    join(office, USERS[3:5], confirm=False)
    family = exchange("Demo: Family", reg_h=two_min, plan_h=day2, auto_h=1 / 60)
    join(family, USERS[1:6])
    friends = exchange("Demo: Friends", reg_h=two_min, plan_h=day2, auto_h=1 / 60, consent_h=24)
    pids = join(friends, USERS[1:4])
    for pid in pids.values():
        org("POST", f"/exchanges/{friends['id']}/restrictions", {"otherParticipantId": pid, "direction": "NOT_GIVE_TO"})
    team = exchange("Demo: Team", reg_h=two_min, plan_h=two_min, auto_h=1 / 60)
    join(team, USERS[1:5])
    print(f"Seeded 4 exchanges with {len(USERS)} demo users in {int(time.time() - started)} s")

    targets = {office["id"]: "REGISTRATION", family["id"]: "DRAW_READY",
               friends["id"]: "RESOLUTION_PENDING", team["id"]: "FINALIZED"}
    names = {office["id"]: office["name"], family["id"]: family["name"], friends["id"]: friends["name"],
             team["id"]: team["name"]}
    deadline = time.time() + (600 if args.wait else 0)
    while True:
        status = {x: org("GET", f"/exchanges/{x}")[1].get("status") for x in targets}
        if all(status[x] == want for x, want in targets.items()) or time.time() >= deadline:
            break
        time.sleep(15)
    for x, want in targets.items():
        mark = "ok" if status[x] == want else f"-> {want} soon" if not args.wait else f"expected {want}"
        print(f"  {names[x]:<22} {status[x]:<20} {mark}")


if __name__ == "__main__":
    main()
