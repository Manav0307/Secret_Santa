"""Log hygiene check (design 7.6, 11.2; Phase 7 task 7.4).

1. Every log group of the stack has a retention period.
2. No log line from the last --minutes contains a token, an email address, an assignment or a
   restriction detail. Run it right after a smoke test so there is something to scan.

Usage:  python scripts/scan_logs.py [--stage dev] [--minutes 120] [--yes-prod]
Prints only counts and the field that matched, never the matching line itself.
"""

import argparse
import re
import sys
import time

from _common import guard_stage, session

# What must never appear in a log line (field names as the code writes them).
FORBIDDEN = {
    "jwt": re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\."),
    "bearer": re.compile(r"Bearer\s+[A-Za-z0-9._-]{20,}"),
    "email address": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "assignment": re.compile(r'"(recipientPid|recipientId|recipientName|giverPid|mapping|assignments)"\s*:'),
    "restriction detail": re.compile(r'"(otherParticipantId|blockedPid|targetPid|edges|restrictions|rkeys)"\s*:'),
    "invite code": re.compile(r'"inviteCode"\s*:\s*"[0-9A-Za-z]{22}"'),
}
# Lines that legitimately contain an "@": SES/Lambda platform lines with no user data.
ALLOWED = (re.compile(r"@timestamp"),)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--stage", default="dev", choices=["dev", "prod"])
    parser.add_argument("--minutes", type=int, default=120)
    parser.add_argument("--yes-prod", action="store_true")
    args = parser.parse_args()
    guard_stage(args.stage, args.yes_prod)
    logs = session().client("logs")

    groups = []
    for prefix in ("/aws/lambda/fn-", "/aws/apigateway/santa-"):
        for page in logs.get_paginator("describe_log_groups").paginate(logGroupNamePrefix=prefix):
            groups += [g for g in page["logGroups"] if g["logGroupName"].endswith(f"-{args.stage}")]
    failures = 0
    print(f"{len(groups)} log groups for {args.stage}")
    for g in groups:
        if not g.get("retentionInDays"):
            print(f"  [FAIL] no retention: {g['logGroupName']}")
            failures += 1
    if not failures:
        print("  [PASS] every log group has a retention period")

    start = int((time.time() - args.minutes * 60) * 1000)
    scanned = 0
    for g in groups:
        hits: dict[str, int] = {}
        for page in logs.get_paginator("filter_log_events").paginate(logGroupName=g["logGroupName"], startTime=start):
            for event in page["events"]:
                scanned += 1
                line = event["message"]
                if any(a.search(line) for a in ALLOWED) and "@" not in line.replace("@timestamp", ""):
                    continue
                for name, pattern in FORBIDDEN.items():
                    if pattern.search(line):
                        hits[name] = hits.get(name, 0) + 1
        if hits:
            failures += 1
            print(f"  [FAIL] {g['logGroupName']}: " + ", ".join(f"{k} x{v}" for k, v in sorted(hits.items())))
    print(f"  scanned {scanned} log lines from the last {args.minutes} min")
    if scanned and failures == 0:
        print("  [PASS] no tokens, email addresses, assignments or restriction details")
    if not scanned:
        print("  [WARN] nothing to scan: run a smoke test first")
    print("\nLOG SCAN " + ("PASSED" if failures == 0 else f"FAILED ({failures})"))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
