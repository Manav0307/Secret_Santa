"""Live end-to-end check of Phase 4 on the dev stack (~15 minutes with dev durations).

Needs test users test1..test5@example.com. test1 organizes and takes part, test2-4 join, test5 is
a stranger. Flow: registration closes -> organizer starts the draw -> everyone reads only their
own assignment -> test2 withdraws -> minimum-change redraw -> planning deadline auto-finalizes ->
gift plan -> exchange completes automatically. Also checks the IAM fence with the policy simulator,
that no assignment data reaches the logs, and that X-Ray has engine -> solver traces.
Usage:  python scripts/smoke_phase4.py
"""

import sys
import time
from datetime import UTC, datetime, timedelta

import smoke_phase2
from _common import load_test_users, session, stack_outputs
from check_assign_fence import check_fence
from smoke_phase2 import Client, check, token_for

USERS = [f"test{i}@example.com" for i in range(1, 6)]
STAGE = "dev"


def wait(label: str, fn, timeout: int = 600, every: int = 10):
    start = time.time()
    while time.time() - start < timeout:
        value = fn()
        if value:
            print(f"  ...{label} after {int(time.time() - start)} s")
            return value
        time.sleep(every)
    print(f"  ...gave up waiting for: {label}")
    return None


def main() -> None:
    sess = session()
    out = stack_outputs(sess, STAGE)
    passwords = load_test_users()
    api = {u: Client(out["ApiUrl"], token_for(sess, out["CliTestsClientId"], u, passwords[u])) for u in USERS}
    org, u2, u3, u4, stranger = (api[u] for u in USERS)
    members = {"test1": org, "test2": u2, "test3": u3, "test4": u4}
    started = time.time()

    print("Create the exchange (2 min registration, 5 min planning)")
    exchange_at = (datetime.now(UTC) + timedelta(minutes=11)).strftime("%Y-%m-%dT%H:%M:%SZ")
    s, ex, _ = org("POST", "/exchanges", {
        "name": "Phase 4 end-to-end", "budgetMin": 500, "budgetMax": 1000, "currency": "INR",
        "timezone": "Asia/Kolkata", "maxParticipants": 10, "consentWindowHours": 1 / 60,
        "schedule": {"registrationDurationHours": 2 / 60, "planningDurationHours": 5 / 60,
                     "exchangeAt": exchange_at, "drawAutoStartHours": 2 / 60}})
    check("create", s == 201, ex)
    x = ex["id"]
    pids = {"test1": ex["participantId"]}
    for name in ("test2", "test3", "test4"):
        c = members[name]
        _, b, _ = c("POST", f"/invites/{ex['inviteCode']}/join")
        pids[name] = b.get("participantId")
        c("POST", f"/exchanges/{x}/confirm")
    for name in ("test1", "test2", "test3", "test4"):
        members[name]("PUT", f"/exchanges/{x}/wishlist", {"note": f"wishlist of {name}", "items": []})

    print("Registration closes -> organizer starts the draw")
    wait("PLANNING", lambda: org("GET", f"/exchanges/{x}")[1].get("status") == "PLANNING", 300)
    s, b, _ = org("POST", f"/exchanges/{x}/draw")
    check("POST /draw -> 202 queued", s == 202 and b == {"status": "queued"}, b)
    check("participant can't start the draw", u2("POST", f"/exchanges/{x}/draw")[0] in (403, 409))
    wait("DRAW_READY", lambda: org("GET", f"/exchanges/{x}")[1].get("status") == "DRAW_READY", 120, 3)

    def assignments() -> dict:
        m = {}
        for name, c in members.items():
            st, body, _ = c("GET", f"/exchanges/{x}/my-assignment")
            if st != 200 or body.get("status") != "ok":
                return {}
            m[name] = body
        return m

    first = assignments()
    giver_to_recipient = {pids[n]: b["recipient"]["participantId"] for n, b in first.items()}
    check("4 assignments form a perfect matching with no self-pairs",
          sorted(giver_to_recipient.values()) == sorted(pids.values())
          and all(g != r for g, r in giver_to_recipient.items()), "invalid")
    name_by_pid = {p: n for n, p in pids.items()}
    check("each sees their recipient's wishlist", all(
        b["wishlist"]["note"] == f"wishlist of {name_by_pid[b['recipient']['participantId']]}"
        for b in first.values()))
    check("provisional: purchase not allowed", all(b["isProvisional"] and not b["purchaseAllowed"]
                                                   for b in first.values()))
    check("stranger gets 404", stranger("GET", f"/exchanges/{x}/my-assignment")[0] == 404)
    _, draw_view, _ = org("GET", f"/exchanges/{x}/draw")
    check("organizer GET /draw has no mapping", "recipient" not in str(draw_view).lower()
          and draw_view.get("version") == 1, draw_view)

    print("test2 withdraws -> minimum-change redraw")
    gone = pids["test2"]
    giver_of_gone = next(g for g, r in giver_to_recipient.items() if r == gone)
    s, b, _ = u2("POST", f"/exchanges/{x}/withdraw", {"reason": "smoke test"})
    check("withdraw during planning", s == 200 and b.get("status") == "withdrawn", b)
    wait("redraw v2", lambda: org("GET", f"/exchanges/{x}/draw")[1].get("version") == 2
         and not org("GET", f"/exchanges/{x}/draw")[1].get("recalculating"), 120, 3)
    members.pop("test2")
    second = assignments()
    after = {pids[n]: b["recipient"]["participantId"] for n, b in second.items()}
    changed = {g for g in after if after[g] != giver_to_recipient[g]}
    expected = {giver_of_gone} if giver_of_gone != giver_to_recipient[gone] else None
    check("3 remaining form a valid matching", sorted(after.values()) == sorted(after) and
          all(g != r for g, r in after.items()))
    check("only the affected giver's recipient changed (when possible)",
          expected is None or changed == expected, (len(changed), expected is None))

    print("Gift plan")
    s, plan, _ = u3("PUT", f"/exchanges/{x}/gift-plan", {"idea": "Board game", "estimatedPrice": 800})
    check("PUT gift plan", s == 200 and plan.get("idea") == "Board game", plan)
    check("GET gift plan", u3("GET", f"/exchanges/{x}/gift-plan")[1].get("idea") == "Board game")

    print("Planning deadline -> auto-finalize")
    wait("FINALIZED", lambda: org("GET", f"/exchanges/{x}")[1].get("status") == "FINALIZED", 480)
    _, mine, _ = u3("GET", f"/exchanges/{x}/my-assignment")
    check("final: purchase allowed", mine.get("purchaseAllowed") is True and mine.get("isProvisional") is False,
          mine)
    s, b, _ = u4("POST", f"/exchanges/{x}/withdraw", {})
    check("withdrawal closed after finalize", s == 409, b)

    print("IAM fence: who may touch ASSIGN# items")
    smoke_phase2.failures += check_fence(sess, STAGE)

    print("Logs: no assignment data")
    logs = sess.client("logs")
    leaks = 0
    for fn in ("exchange-engine", "api-wishlist", "api-draw", "solver", "stream-router"):
        for term in ('"recipientPid"', f'"{giver_of_gone}"'):
            resp = logs.filter_log_events(logGroupName=f"/aws/lambda/fn-{fn}-{STAGE}", filterPattern=term,
                                          startTime=int(started * 1000) - 60000)
            leaks += sum(1 for e in resp.get("events", []) if "recipientPid" in e["message"]
                         or ("assignment" in e["message"].lower() and giver_of_gone in e["message"]))
    check("no recipientPid / assignment in logs", leaks == 0, leaks)

    print("X-Ray: engine -> solver")
    xray = sess.client("xray")
    services, token = set(), None
    while True:
        kw = {"StartTime": datetime.fromtimestamp(started - 60, UTC), "EndTime": datetime.now(UTC)}
        if token:
            kw["NextToken"] = token
        page = xray.get_trace_summaries(**kw)
        services |= {sid.get("Name") for t in page["TraceSummaries"] for sid in t.get("ServiceIds", [])}
        token = page.get("NextToken")
        if not token:
            break
    check("traces include fn-exchange-engine and fn-solver",
          {f"fn-exchange-engine-{STAGE}", f"fn-solver-{STAGE}"} <= services, sorted(filter(None, services)))

    print("Exchange date + 3 min -> auto-complete")
    wait("COMPLETED", lambda: org("GET", f"/exchanges/{x}")[1].get("status") == "COMPLETED", 900, 20)
    check("COMPLETED", org("GET", f"/exchanges/{x}")[1].get("status") == "COMPLETED")

    failures = smoke_phase2.failures
    print(f"\n{'ALL CHECKS PASSED' if failures == 0 else f'{failures} CHECK(S) FAILED'} "
          f"in {int(time.time() - started)} s")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
