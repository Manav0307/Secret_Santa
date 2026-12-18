"""Live check of the Phase 3 event backbone on the dev stack (takes ~5 minutes).

Needs test users test1..test4@example.com (create_test_user.py --count 4).
  A: organizer + 2 confirmed  -> registration closes -> PLANNING -> draw auto-start requested
  B: organizer + 1 confirmed  -> registration closes -> DISMISSED, schedules gone, counters released
  C: organizer only, cancelled -> schedules gone, counters released
Also follows one correlationId from the API through the stream router to the engine logs.
Usage:  python scripts/smoke_phase3.py
"""

import sys
import time
from datetime import UTC, datetime, timedelta

import smoke_phase2
from _common import load_test_users, session, stack_outputs
from smoke_phase2 import Client, check, token_for

USERS = [f"test{i}@example.com" for i in range(1, 5)]
GROUP = "secret-santa-dev"


def body(name: str) -> dict:
    exchange_at = (datetime.now(UTC) + timedelta(minutes=12)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"name": name, "timezone": "Asia/Kolkata", "maxParticipants": 10, "consentWindowHours": 1 / 60,
            "schedule": {"registrationDurationHours": 2 / 60, "planningDurationHours": 4 / 60,
                         "exchangeAt": exchange_at, "drawAutoStartHours": 1 / 60}}


def schedules_for(sched, exchange_id: str) -> list[str]:
    resp = sched.list_schedules(GroupName=GROUP, NamePrefix=f"ex-{exchange_id}-")
    return sorted(s["Name"].removeprefix(f"ex-{exchange_id}-") for s in resp["Schedules"])


def wait_for(org: Client, exchange_id: str, pred, label: str, timeout: int = 420) -> dict:
    start = time.time()
    while time.time() - start < timeout:
        _, view, _ = org("GET", f"/exchanges/{exchange_id}")
        if pred(view):
            print(f"  ...{label} after {int(time.time() - start)} s")
            return view
        time.sleep(10)
    return view


def main() -> None:
    sess = session()
    out = stack_outputs(sess, "dev")
    passwords = load_test_users()
    api = {u: Client(out["ApiUrl"], token_for(sess, out["CliTestsClientId"], u, passwords[u])) for u in USERS}
    org, u2, u3, u4 = (api[u] for u in USERS)
    sched, logs = sess.client("scheduler"), sess.client("logs")

    limits_before = org("GET", "/me")[1]["limits"]
    print("Create A, B, C")
    s, a, h = org("POST", "/exchanges", body("Phase 3 check A (planning)"))
    check("create A", s == 201, a)
    correlation_id = {k.lower(): v for k, v in h.items()}.get("apigw-requestid")
    s, b, _ = org("POST", "/exchanges", body("Phase 3 check B (dismissed)"))
    check("create B", s == 201, b)
    s, c, _ = org("POST", "/exchanges", body("Phase 3 check C (cancelled)"))
    check("create C", s == 201, c)
    for user in (u2, u3):
        user("POST", f"/invites/{a['inviteCode']}/join")
        user("POST", f"/exchanges/{a['id']}/confirm")
    u4("POST", f"/invites/{b['inviteCode']}/join")
    u4("POST", f"/exchanges/{b['id']}/confirm")

    time.sleep(15)
    names = schedules_for(sched, a["id"])
    check("A has registration_close + draw_autostart schedules",
          names == ["draw_autostart", "registration_close"], names)

    print("Cancel C")
    s, r, _ = org("POST", f"/exchanges/{c['id']}/cancel", {"reason": "phase 3 check"})
    check("cancel C", s == 200 and r.get("status") == "CANCELLED", r)
    time.sleep(20)
    check("C schedules deleted", schedules_for(sched, c["id"]) == [], schedules_for(sched, c["id"]))

    print("Waiting for registration to close (2 min) ...")
    view = wait_for(org, a["id"], lambda v: v.get("status") != "REGISTRATION", "A left REGISTRATION")
    check("A -> PLANNING", view.get("status") == "PLANNING", view.get("status"))
    view = wait_for(org, b["id"], lambda v: v.get("status") != "REGISTRATION", "B left REGISTRATION", 120)
    check("B -> DISMISSED", view.get("status") == "DISMISSED", view.get("status"))
    time.sleep(20)
    check("B schedules deleted", schedules_for(sched, b["id"]) == [], schedules_for(sched, b["id"]))

    print("Waiting for draw auto-start (1 min after close) ...")
    events: list = []
    for _ in range(24):
        _, audit, _ = org("GET", f"/exchanges/{a['id']}/audit")
        events = [i.get("eventType") for i in audit.get("items", [])]
        if "DRAW_REQUESTED" in events:
            break
        time.sleep(10)
    check("A audit shows DRAW_REQUESTED (auto)", "DRAW_REQUESTED" in events, events)

    limits_after = org("GET", "/me")[1]["limits"]
    check("organizer counters released for B and C (A still counts)",
          limits_after["organizedActive"] == limits_before["organizedActive"] + 1,
          (limits_before, limits_after))

    print("Correlation ID through the logs")
    found = {}
    for fn in ("fn-api-exchanges-dev", "fn-stream-router-dev", "fn-exchange-engine-dev"):
        resp = logs.filter_log_events(logGroupName=f"/aws/lambda/{fn}", filterPattern=f'"{correlation_id}"',
                                      startTime=int((time.time() - 1800) * 1000))
        found[fn] = len(resp.get("events", []))
    check(f"correlationId {correlation_id} seen in API, router and engine logs",
          bool(correlation_id) and found["fn-stream-router-dev"] > 0 and found["fn-exchange-engine-dev"] > 0, found)

    failures = smoke_phase2.failures
    print(f"\n{'ALL CHECKS PASSED' if failures == 0 else f'{failures} CHECK(S) FAILED'}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
