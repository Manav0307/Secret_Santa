"""Live check of Phase 5 (infeasibility resolution) on the dev stack (~6 minutes with dev durations).

Three exchanges run side by side, each with test1 (organizer, taking part) + test2..test4, and test1
refusing to give to all three others, so no draw is possible until one restriction is relaxed:
  A  test1 accepts the proposal               -> DRAW_READY, test1 gives to that person
  B  test1 declines, then accepts round 2     -> a different restriction is proposed, DRAW_READY
  C  test1 declines every proposal            -> DISMISSED with PROVEN_INFEASIBLE
Also: organizer summary is aggregates only, others see no proposals, stranger 404, DLQs empty,
no ERROR logs and no restriction data in the logs. A and B are cancelled at the end.
Usage:  python scripts/smoke_phase5.py
"""

import base64
import json
import sys
import time
from datetime import UTC, datetime, timedelta

import smoke_phase2
from _common import load_test_users, session, stack_outputs
from smoke_phase2 import Client, check, token_for
from smoke_phase4 import wait

USERS = [f"test{i}@example.com" for i in range(1, 6)]
STAGE = "dev"


def restriction_recipient(restriction_id: str) -> str:
    raw = base64.urlsafe_b64decode(restriction_id + "=" * (-len(restriction_id) % 4)).decode()
    return raw.split("#")[1]


def main() -> None:
    sess = session()
    out = stack_outputs(sess, STAGE)
    passwords = load_test_users()
    api = {u: Client(out["ApiUrl"], token_for(sess, out["CliTestsClientId"], u, passwords[u])) for u in USERS}
    org, u2, u3, u4, stranger = (api[u] for u in USERS)
    others = {"test2": u2, "test3": u3, "test4": u4}
    started = time.time()

    print("Create exchanges A, B, C (2 min registration, 12 min planning, 5 min consent window)")
    exchange_at = (datetime.now(UTC) + timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
    ex = {}
    for label in "ABC":
        s, body, _ = org("POST", "/exchanges", {
            "name": f"Phase 5 scenario {label}", "budgetMin": 500, "budgetMax": 1000, "currency": "INR",
            "timezone": "Asia/Kolkata", "maxParticipants": 10, "consentWindowHours": 5 / 60,
            "schedule": {"registrationDurationHours": 2 / 60, "planningDurationHours": 12 / 60,
                         "exchangeAt": exchange_at, "drawAutoStartHours": 6 / 60}})
        check(f"create {label}", s == 201, body)
        x = body["id"]
        pids = {}
        for name, c in others.items():
            _, b, _ = c("POST", f"/invites/{body['inviteCode']}/join")
            pids[name] = b.get("participantId")
            c("POST", f"/exchanges/{x}/confirm")
        for name in others:
            s, b, _ = org("POST", f"/exchanges/{x}/restrictions",
                          {"otherParticipantId": pids[name], "direction": "NOT_GIVE_TO"})
            check(f"{label}: test1 won't give to {name}", s == 201, b)
        ex[label] = x

    print("Registration closes -> organizer starts the draw -> resolution")
    for label, x in ex.items():
        wait(f"{label} PLANNING", lambda x=x: org("GET", f"/exchanges/{x}")[1].get("status") == "PLANNING", 300)
        s, b, _ = org("POST", f"/exchanges/{x}/draw")
        check(f"{label}: POST /draw -> 202", s == 202, b)
    for label, x in ex.items():
        wait(f"{label} RESOLUTION_PENDING",
             lambda x=x: org("GET", f"/exchanges/{x}")[1].get("status") == "RESOLUTION_PENDING", 120, 3)

    a = ex["A"]
    s, summ, _ = org("GET", f"/exchanges/{a}/resolution")
    check("summary: 1 change, 1 person, 3 optimal options, 1 pending",
          s == 200 and summ.get("minimumChangesRequired") == 1 and summ.get("participantsAffected") == 1
          and summ.get("optimalSolutionsFound") == 3 and summ.get("approvals", {}).get("pending") == 1, summ)
    text = json.dumps(summ)
    check("summary has no names or ids", not any(n in text for n in ("test", "Test", "restriction", "rkeys")), summ)
    check("participant can't read the summary", u2("GET", f"/exchanges/{a}/resolution")[0] == 403)
    check("stranger gets 404", stranger("GET", f"/exchanges/{a}/resolution/my-proposals")[0] == 404)
    check("others have no proposals",
          all(c("GET", f"/exchanges/{a}/resolution/my-proposals")[1].get("proposals") == [] for c in others.values()))
    check("draw state needs_consent", org("GET", f"/exchanges/{a}/draw")[1].get("state") == "needs_consent")

    def my_props(x):
        return org("GET", f"/exchanges/{x}/resolution/my-proposals")[1].get("proposals", [])

    print("A: accept -> draw")
    [prop] = my_props(a)
    check("proposal has the neutral message", "preventing a valid draw" in prop.get("message", ""), prop)
    check("someone else can't answer it",
          u2("POST", f"/exchanges/{a}/resolution/proposals/{prop['proposalId']}/respond",
             {"decision": "DECLINE"})[0] == 404)
    s, b, _ = org("POST", f"/exchanges/{a}/resolution/proposals/{prop['proposalId']}/respond", {"decision": "ACCEPT"})
    check("ACCEPT", s == 200 and b.get("status") == "accepted", b)
    wait("A DRAW_READY", lambda: org("GET", f"/exchanges/{a}")[1].get("status") == "DRAW_READY", 120, 3)
    _, mine, _ = org("GET", f"/exchanges/{a}/my-assignment")
    check("test1 gives to the person whose restriction was relaxed",
          mine.get("recipient", {}).get("participantId") == restriction_recipient(prop["restriction"]["id"]))

    print("B: decline, then accept round 2")
    b_ex = ex["B"]
    [p1] = my_props(b_ex)
    org("POST", f"/exchanges/{b_ex}/resolution/proposals/{p1['proposalId']}/respond", {"decision": "DECLINE"})
    p2 = wait("B round 2", lambda: [p for p in my_props(b_ex) if p["proposalId"] != p1["proposalId"]], 120, 3)
    check("round 2 proposes a different restriction",
          bool(p2) and p2[0]["restriction"]["id"] != p1["restriction"]["id"])
    check("summary shows 1 rejected round",
          org("GET", f"/exchanges/{b_ex}/resolution")[1].get("rejectedRoundsThisCycle") == 1)
    if p2:
        org("POST", f"/exchanges/{b_ex}/resolution/proposals/{p2[0]['proposalId']}/respond", {"decision": "ACCEPT"})
    wait("B DRAW_READY", lambda: org("GET", f"/exchanges/{b_ex}")[1].get("status") == "DRAW_READY", 120, 3)
    check("B DRAW_READY", org("GET", f"/exchanges/{b_ex}")[1].get("status") == "DRAW_READY")

    print("C: decline everything -> PROVEN_INFEASIBLE")
    c_ex, seen = ex["C"], set()
    for _ in range(3):
        props = wait("C proposal", lambda: [p for p in my_props(c_ex) if p["proposalId"] not in seen], 120, 3)
        if not props:
            break
        seen.add(props[0]["proposalId"])
        org("POST", f"/exchanges/{c_ex}/resolution/proposals/{props[0]['proposalId']}/respond",
            {"decision": "DECLINE"})
    wait("C DISMISSED", lambda: org("GET", f"/exchanges/{c_ex}")[1].get("status") == "DISMISSED", 120, 3)
    _, view, _ = org("GET", f"/exchanges/{c_ex}")
    check("C DISMISSED with PROVEN_INFEASIBLE", view.get("status") == "DISMISSED"
          and view.get("terminalReason") == "PROVEN_INFEASIBLE", {k: view.get(k) for k in ("status", "terminalReason")})

    print("Clean up: cancel A and B")
    for x in (a, b_ex):
        check("cancel", org("POST", f"/exchanges/{x}/cancel", {})[0] == 200)

    print("Queues and logs")
    sqs = sess.client("sqs")
    for q in (f"engine-dlq-{STAGE}.fifo", f"stream-failures-{STAGE}"):
        url = sqs.get_queue_url(QueueName=q)["QueueUrl"]
        n = int(sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["ApproximateNumberOfMessages"])
                ["Attributes"]["ApproximateNumberOfMessages"])
        check(f"{q} empty", n == 0, n)
    logs = sess.client("logs")
    for fn in ("exchange-engine", "api-resolution", "solver", "stream-router"):
        group = f"/aws/lambda/fn-{fn}-{STAGE}"
        errors = logs.filter_log_events(logGroupName=group, filterPattern='"ERROR"',
                                        startTime=int(started * 1000)).get("events", [])
        leaks = logs.filter_log_events(logGroupName=group, filterPattern='"rkeys"',
                                       startTime=int(started * 1000)).get("events", [])
        check(f"fn-{fn}: no errors, no restriction data", not errors and not leaks, (len(errors), len(leaks)))

    failures = smoke_phase2.failures
    print(f"\n{'ALL CHECKS PASSED' if failures == 0 else f'{failures} CHECK(S) FAILED'} "
          f"in {int(time.time() - started)} s")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
