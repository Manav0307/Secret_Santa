"""Send an exchange's engine message again (runbooks: DLQ alarm, stuck exchange, missed deadline).

Safe because the engine is idempotent: every handler re-reads the exchange and ignores a message
that no longer applies. By default it sends SCHEDULE_SYNC: the engine re-creates the exchange's
deadline schedules and sends any deadline that is already due straight to itself, which is also
the fix for a missed deadline. --deadline re-sends one deadline exactly as its schedule would.

Usage:
    python scripts/replay_event.py --exchange <id>                         # SCHEDULE_SYNC
    python scripts/replay_event.py --exchange <id> --deadline planning_close
    python scripts/replay_event.py --from-dlq [--max 10]                   # move engine DLQ back
    add --stage prod --yes-prod for prod
"""

import argparse
import json
import sys
import time

from _common import guard_stage, session

DEADLINES = ("registration_close", "draw_autostart", "planning_close", "complete")


def queue_url(sqs, name: str) -> str:
    return sqs.get_queue_url(QueueName=name)["QueueUrl"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--stage", default="dev", choices=["dev", "prod"])
    parser.add_argument("--yes-prod", action="store_true")
    parser.add_argument("--exchange", help="exchange ID")
    parser.add_argument("--deadline", choices=DEADLINES, help="send this deadline message now")
    parser.add_argument("--from-dlq", action="store_true", help="move messages from engine-dlq back to the engine")
    parser.add_argument("--max", type=int, default=10)
    args = parser.parse_args()
    guard_stage(args.stage, args.yes_prod)
    sess = session()
    sqs = sess.client("sqs")
    engine = queue_url(sqs, f"engine-{args.stage}.fifo")

    if args.from_dlq:
        dlq, moved = queue_url(sqs, f"engine-dlq-{args.stage}.fifo"), 0
        while moved < args.max:
            msgs = sqs.receive_message(QueueUrl=dlq, MaxNumberOfMessages=1, WaitTimeSeconds=2,
                                       AttributeNames=["MessageGroupId"]).get("Messages", [])
            if not msgs:
                break
            m = msgs[0]
            body = json.loads(m["Body"])
            sqs.send_message(QueueUrl=engine, MessageBody=m["Body"],
                             MessageGroupId=m["Attributes"]["MessageGroupId"],
                             MessageDeduplicationId=f"replay-{m['MessageId']}")
            sqs.delete_message(QueueUrl=dlq, ReceiptHandle=m["ReceiptHandle"])
            moved += 1
            print(f"replayed {body.get('type')} for {body.get('exchangeId') or 'a user'}")
        print(f"{moved} message(s) moved back to the engine queue")
        return

    if not args.exchange:
        parser.error("give --exchange or --from-dlq")
    if args.deadline:  # the schedule's own message body (same JSON the sweep would send)
        try:
            sched = sess.client("scheduler").get_schedule(GroupName=f"secret-santa-{args.stage}",
                                                          Name=f"ex-{args.exchange}-{args.deadline}")
        except sess.client("scheduler").exceptions.ResourceNotFoundException:
            sys.exit("No such schedule (already fired and deleted?). Run without --deadline: SCHEDULE_SYNC "
                     "re-creates the schedules and sends any due deadline.")
        raw = sched["Target"]["Input"]
    else:
        raw = json.dumps({"type": "SCHEDULE_SYNC", "exchangeId": args.exchange, "payload": {"reason": "replay"}},
                         sort_keys=True)
    body = json.loads(raw)
    sqs.send_message(QueueUrl=engine, MessageBody=raw, MessageGroupId=args.exchange,
                     MessageDeduplicationId=f"replay-{args.exchange}-{int(time.time())}")
    print(f"sent {body['type']}" + (f" ({args.deadline})" if args.deadline else "") + f" for {args.exchange}")


if __name__ == "__main__":
    sys.exit(main())
