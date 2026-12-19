"""Live check of Phase 6 (notifications, emails, reminders, incidents) on dev (~12 minutes).

test1 organizes and takes part; in dev its emails are redirected to the verified inbox in SSM
(/secretsanta/dev/email-redirects). test2-4 join; every other address is skipped (SES sandbox).
test1 refuses to give to everyone else, so the auto-started draw needs test1's consent.

Expected emails to the redirected inbox, in order:
  registration_reminder, draw_reminder, consent_requested, draw_ready, finalize_reminder,
  draw_finalized, exchange_reminder, incident_reported, exchange_cancelled
Also: test2 turns email off -> in-app only; notification endpoints; incidents privacy; DLQs empty;
no addresses or errors in the notifier logs.
Usage:  python scripts/smoke_phase6.py
"""

import sys
import time
from datetime import UTC, datetime, timedelta

import smoke_phase2
from _common import load_test_users, session, stack_outputs
from smoke_phase2 import Client, check, token_for
from smoke_phase4 import wait

USERS = [f"test{i}@example.com" for i in range(1, 6)]
STAGE = "dev"
EXPECTED = ["registration_reminder", "draw_reminder", "consent_requested", "draw_ready", "finalize_reminder",
            "draw_finalized", "exchange_reminder", "incident_reported", "exchange_cancelled"]


def main() -> None:
    sess = session()
    out = stack_outputs(sess, STAGE)
    passwords = load_test_users()
    api = {u: Client(out["ApiUrl"], token_for(sess, out["CliTestsClientId"], u, passwords[u])) for u in USERS}
    org, u2, u3, u4, stranger = (api[u] for u in USERS)
    table = sess.resource("dynamodb").Table(out["TableName"])
    started = time.time()
    org_uid = org("GET", "/me")[1]["userId"]
    u2_uid = u2("GET", "/me")[1]["userId"]

    def notes(uid: str) -> list[dict]:
        resp = table.query(KeyConditionExpression="PK = :pk AND begins_with(SK, :n)",
                           ExpressionAttributeValues={":pk": f"USER#{uid}", ":n": "NOTIF#"}, ConsistentRead=True)
        return resp["Items"]

    def mine(uid: str) -> list[dict]:  # this exchange only (other smoke tests may run alongside)
        return [n for n in notes(uid) if (n.get("data") or {}).get("exchangeId") == x]

    def emailed(uid: str, kind: str) -> bool:
        return any(n["kind"] == kind and n.get("emailStatus") == "sent" for n in mine(uid))

    print("test2 turns email off")
    check("PATCH /me emailNotifications=false", u2("PATCH", "/me", {"emailNotifications": False})[0] == 200)

    print("Create the exchange (3 min registration, 6 min planning, auto-start 2 min after)")
    exchange_at = (datetime.now(UTC) + timedelta(minutes=13)).strftime("%Y-%m-%dT%H:%M:%SZ")
    s, ex, _ = org("POST", "/exchanges", {
        "name": "Phase 6 notifications", "budgetMin": 500, "budgetMax": 1000, "currency": "INR",
        "timezone": "Asia/Kolkata", "maxParticipants": 10, "consentWindowHours": 2 / 60,
        "schedule": {"registrationDurationHours": 3 / 60, "planningDurationHours": 6 / 60,
                     "exchangeAt": exchange_at, "drawAutoStartHours": 2 / 60}})
    check("create", s == 201, ex)
    x = ex["id"]
    pids = {}
    for name, c in (("test2", u2), ("test3", u3), ("test4", u4)):
        _, b, _ = c("POST", f"/invites/{ex['inviteCode']}/join")
        pids[name] = b.get("participantId")
        c("POST", f"/exchanges/{x}/confirm")
        c("PUT", f"/exchanges/{x}/wishlist", {"note": f"wishlist of {name}", "items": []})
    for name in pids:
        org("POST", f"/exchanges/{x}/restrictions", {"otherParticipantId": pids[name], "direction": "NOT_GIVE_TO"})

    def got(kind: str, timeout: int = 300) -> bool:
        ok = wait(kind, lambda: emailed(org_uid, kind), timeout, 5)
        check(f"email sent: {kind}", bool(ok))
        return bool(ok)

    print("Registration reminder (test1 has no wishlist) -> registration closes -> draw reminder")
    got("registration_reminder")
    got("draw_reminder", 360)

    print("Auto-start -> no valid draw -> consent request to test1 -> accept -> draw_ready")
    got("consent_requested", 300)
    props = wait("proposal", lambda: org("GET", f"/exchanges/{x}/resolution/my-proposals")[1].get("proposals"), 60, 3)
    if props:
        org("POST", f"/exchanges/{x}/resolution/proposals/{props[0]['proposalId']}/respond", {"decision": "ACCEPT"})
    got("draw_ready", 120)
    u2_done = wait("test2 processed", lambda: [n for n in mine(u2_uid) if n["kind"] == "draw_ready"
                                               and n.get("emailStatus") not in (None, "pending")], 60, 3)
    check("test2 has in-app notifications but no email (opted out)",
          bool(u2_done) and all(n.get("emailSkipReason") == "opted_out" for n in mine(u2_uid)
                                if n.get("emailStatus") not in (None, "pending")))

    print("In-app endpoints")
    s, page, _ = org("GET", "/me/notifications")
    check("GET /me/notifications", s == 200 and page.get("items") and page.get("unreadCount", 0) >= 1, page)
    nid = page["items"][0]["notificationId"]
    check("mark read", org("POST", f"/me/notifications/{nid}/read")[0] == 200)
    check("someone else can't mark it", u3("POST", f"/me/notifications/{nid}/read")[0] == 404)

    print("Finalize reminder -> auto-finalize")
    got("finalize_reminder", 360)
    got("draw_finalized", 180)

    print("Incident")
    s, inc, _ = u3("POST", f"/exchanges/{x}/incidents", {"type": "OTHER", "description": "smoke test incident"})
    check("report incident", s == 201, inc)
    check("others don't see it", u4("GET", f"/exchanges/{x}/incidents")[1].get("incidents") == [])
    check("stranger 404", stranger("GET", f"/exchanges/{x}/incidents")[0] == 404)
    check("organizer sees it", len(org("GET", f"/exchanges/{x}/incidents")[1].get("incidents", [])) == 1)
    got("incident_reported", 120)

    print("Exchange reminder -> cancel")
    got("exchange_reminder", 300)
    check("cancel", org("POST", f"/exchanges/{x}/cancel", {"reason": "end of smoke test"})[0] == 200)
    got("exchange_cancelled", 120)

    print("Queues and logs")
    sqs = sess.client("sqs")
    for q in (f"notify-dlq-{STAGE}", f"engine-dlq-{STAGE}.fifo", f"stream-failures-{STAGE}"):
        url = sqs.get_queue_url(QueueName=q)["QueueUrl"]
        n = int(sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["ApproximateNumberOfMessages"])
                ["Attributes"]["ApproximateNumberOfMessages"])
        check(f"{q} empty", n == 0, n)
    logs = sess.client("logs")
    for fn in ("notifier", "exchange-engine", "stream-router", "api-incidents", "api-me"):
        group = f"/aws/lambda/fn-{fn}-{STAGE}"
        errors = logs.filter_log_events(logGroupName=group, filterPattern='"ERROR"',
                                        startTime=int(started * 1000)).get("events", [])
        leaks = logs.filter_log_events(logGroupName=group, filterPattern='"@"',
                                       startTime=int(started * 1000)).get("events", [])
        leaks = [e for e in leaks if "@example.com" in e["message"] or "gmail" in e["message"].lower()]
        check(f"fn-{fn}: no errors, no email addresses", not errors and not leaks, (len(errors), len(leaks)))

    print(f"\nCheck your inbox: {len(EXPECTED)} emails expected, in this order:\n  " + "\n  ".join(EXPECTED))
    failures = smoke_phase2.failures
    print(f"\n{'ALL CHECKS PASSED' if failures == 0 else f'{failures} CHECK(S) FAILED'} "
          f"in {int(time.time() - started)} s")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
