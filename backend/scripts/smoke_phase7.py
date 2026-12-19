"""Live check of Phase 7 on dev (~3 minutes): account deletion, daily job, monitoring resources.

A throwaway Cognito user (deleteme-<random>@example.com) is created for the deletion check, with a
random password that only lives in memory. test1-5 are never deleted or changed: test1 only
organizes the exchange the throwaway user joins, and cancels it at the end.

  1. throwaway organizes a running exchange -> DELETE /me is 409 ACCOUNT_IN_USE -> cancels it
  2. throwaway joins test1's exchange, confirms, writes a wishlist -> DELETE /me -> 202
  3. the engine withdraws them, anonymizes the rows, deletes their data and their Cognito login
  4. the daily job runs cleanly; dashboard, alarms and saved queries exist; DLQs are empty
  --alarms   also puts every alarm into ALARM once (one email each to the ops address), then OK

Usage:  python scripts/smoke_phase7.py [--alarms]
"""

import argparse
import json
import secrets
import sys
import time
from datetime import UTC, datetime, timedelta

import smoke_phase2
from _common import load_test_users, session, stack_outputs
from botocore.exceptions import ClientError
from create_test_user import _password, create
from smoke_phase2 import Client, check, token_for
from smoke_phase4 import wait

STAGE = "dev"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--alarms", action="store_true")
    args = parser.parse_args()
    sess = session()
    out = stack_outputs(sess, STAGE)
    started = time.time()
    table = sess.resource("dynamodb").Table(out["TableName"])
    cognito = sess.client("cognito-idp")
    passwords = load_test_users()
    org = Client(out["ApiUrl"], token_for(sess, out["CliTestsClientId"], "test1@example.com",
                                          passwords["test1@example.com"]))

    print("Throwaway user")
    email = f"deleteme-{secrets.token_hex(4)}@example.com"
    temp = {email: _password()}
    create(sess, out, out["TableName"], email, "Delete Me", temp)
    gone = Client(out["ApiUrl"], token_for(sess, out["CliTestsClientId"], email, temp[email]))
    uid = gone("GET", "/me")[1]["userId"]

    def exchange(c: Client, name: str) -> dict:
        exchange_at = (datetime.now(UTC) + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
        s, ex, _ = c("POST", "/exchanges", {
            "name": name, "budgetMin": 500, "budgetMax": 1000, "currency": "INR", "timezone": "Asia/Kolkata",
            "maxParticipants": 10, "schedule": {"registrationDurationHours": 1, "planningDurationHours": 1,
                                                "exchangeAt": exchange_at}})
        check(f"create '{name}'", s == 201, ex)
        return ex

    print("1. Blocked while organizing a running exchange")
    own = exchange(gone, "Phase 7 deletion (own)")
    s, body, _ = gone("DELETE", "/me")
    check("DELETE /me -> 409 ACCOUNT_IN_USE", s == 409 and body.get("error", {}).get("code") == "ACCOUNT_IN_USE", body)
    check("cancel own exchange", gone("POST", f"/exchanges/{own['id']}/cancel", {"reason": "smoke"})[0] == 200)

    print("2. Join test1's exchange, then delete the account")
    ex = exchange(org, "Phase 7 deletion")
    x = ex["id"]
    s, joined, _ = gone("POST", f"/invites/{ex['inviteCode']}/join")
    check("join", s == 201, joined)
    pid = joined.get("participantId")
    check("confirm", gone("POST", f"/exchanges/{x}/confirm")[0] == 200)
    check("wishlist", gone("PUT", f"/exchanges/{x}/wishlist", {"note": "smoke wishlist", "items": []})[0] in (200, 201))
    before = org("GET", f"/exchanges/{x}")[1].get("counts", {}).get("active")
    s, body, _ = gone("DELETE", "/me")
    check("DELETE /me -> 202", s == 202 and body.get("status") == "deletion_scheduled", body)

    print("3. Engine work")

    def login_gone() -> bool:
        try:
            cognito.admin_get_user(UserPoolId=out["UserPoolId"], Username=email)
            return False
        except ClientError as exc:
            return exc.response["Error"]["Code"] == "UserNotFoundException"
    check("Cognito user deleted", bool(wait("cognito delete", login_gone, 120, 3)))
    part = table.get_item(Key={"PK": f"EX#{x}", "SK": f"PART#{pid}"}, ConsistentRead=True).get("Item", {})
    check("withdrawn and anonymized", part.get("status") == "withdrawn" and part.get("displayName") == "Deleted user"
          and str(part.get("userId", "")).startswith("sha256:") and "GSI1PK" not in part)
    check("member link deleted", "Item" not in table.get_item(Key={"PK": f"EX#{x}", "SK": f"MEMBER#{uid}"}))
    check("wishlist deleted", "Item" not in table.get_item(Key={"PK": f"EX#{x}", "SK": f"WISH#{pid}"}))
    own_meta = table.get_item(Key={"PK": f"EX#{own['id']}", "SK": "META"}, ConsistentRead=True).get("Item", {})
    check("organizer of the cancelled exchange anonymized", own_meta.get("organizerName") == "Deleted user"
          and str(own_meta.get("organizerId", "")).startswith("sha256:"))
    rest = table.query(KeyConditionExpression="PK = :pk", ExpressionAttributeValues={":pk": f"USER#{uid}"},
                       ConsistentRead=True)["Items"]
    check("only a tombstone is left", len(rest) == 1 and rest[0].get("deletedAt") and "email" not in rest[0],
          [i["SK"] for i in rest])
    after = org("GET", f"/exchanges/{x}")[1].get("counts", {}).get("active")
    check("active count went down", isinstance(before, int) and after == before - 1, (before, after))
    check("the old token can't bring the profile back", gone("GET", "/me")[0] == 403)
    check("cancel test1's exchange", org("POST", f"/exchanges/{x}/cancel", {"reason": "end of smoke test"})[0] == 200)

    print("4. Daily job, monitoring, queues")
    resp = sess.client("lambda").invoke(FunctionName=f"fn-scheduler-{STAGE}", Payload=json.dumps({"job": "daily"}))
    result = json.loads(resp["Payload"].read())
    check("daily job ran (purge + invite counters)", "FunctionError" not in resp and "purgesQueued" in result, result)
    cw = sess.client("cloudwatch")
    check("dashboard exists", bool(cw.get_dashboard(DashboardName=f"SecretSanta-{STAGE}").get("DashboardBody")))
    alarms = cw.describe_alarms(AlarmNamePrefix=f"santa-{STAGE}-")["MetricAlarms"]
    check("13 alarms, all with the ops topic", len(alarms) == 13 and all(a["AlarmActions"] for a in alarms),
          [a["AlarmName"] for a in alarms])
    queries = sess.client("logs").describe_query_definitions(queryDefinitionNamePrefix=f"SecretSanta-{STAGE}")
    names = [q["name"] for q in queries["queryDefinitions"] if q["name"].startswith(f"SecretSanta-{STAGE}/")]
    check("5 saved queries", len(names) == 5, names)
    sqs = sess.client("sqs")
    time.sleep(10)
    for q in (f"notify-dlq-{STAGE}", f"engine-dlq-{STAGE}.fifo", f"stream-failures-{STAGE}"):
        url = sqs.get_queue_url(QueueName=q)["QueueUrl"]
        n = int(sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["ApproximateNumberOfMessages"])
                ["Attributes"]["ApproximateNumberOfMessages"])
        check(f"{q} empty", n == 0, n)

    if args.alarms:
        print("Alarm test: each alarm -> ALARM (an email per alarm), back to OK on its next evaluation")
        for a in alarms:
            cw.set_alarm_state(AlarmName=a["AlarmName"], StateValue="ALARM",
                               StateReason="Phase 7 smoke test: deliberate test of the alert email")
        print(f"  {len(alarms)} alarms set; check the ops inbox")

    failures = smoke_phase2.failures
    print(f"\n{'ALL CHECKS PASSED' if failures == 0 else f'{failures} CHECK(S) FAILED'} "
          f"in {int(time.time() - started)} s")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
