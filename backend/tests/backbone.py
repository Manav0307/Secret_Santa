"""Pipeline test plumbing: API -> EVT# -> (simulated stream) -> router -> engine FIFO (moto) -> engine.

The `bb` fixture (in conftest.py) gives moto SQS + EventBridge Scheduler and a local solver
behind a fake Lambda client. DynamoDB stays on DynamoDB Local.
"""

import importlib.util
import io
import json
from datetime import timedelta

from boto3.dynamodb.types import TypeSerializer
from botocore.exceptions import ClientError

from santa import clock, db, keys, schedules
from tests.conftest import BACKEND, FakeContext, load_function
from tests.helpers import create_exchange, items, join, join_and_confirm, make_user

_ser = TypeSerializer()
ROUTER = load_function("stream_router")
ENGINE = load_function("exchange_engine")
SCHEDULER = load_function("scheduler")
NOTIFIER = load_function("notifier")
GROUP = "secret-santa-test"

_spec = importlib.util.spec_from_file_location("solver_app_bb", BACKEND / "solver" / "app.py")
SOLVER = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(SOLVER)


class LocalSolver:
    """Stands in for `lambda.invoke(fn-solver)`; counts calls and can be made to fail."""

    def __init__(self):
        self.calls = 0
        self.fail = False
        self.relax_status = None  # e.g. "UNKNOWN" to simulate a CP-SAT timeout

    def invoke(self, FunctionName, InvocationType, Payload):  # noqa: N803 (boto3 signature)
        self.calls += 1
        if self.fail:
            raise RuntimeError("solver unavailable (test)")
        event = json.loads(Payload)
        if event.get("mode") == "relax" and self.relax_status:
            out = {"status": self.relax_status, "solveMs": 1}
        else:
            out = SOLVER.handler(event, None)
        return {"StatusCode": 200, "Payload": io.BytesIO(json.dumps(out).encode())}


class FakeCognito:
    """Stands in for cognito-idp: records AdminDeleteUser calls."""

    def __init__(self):
        self.deleted: list[str] = []

    def admin_delete_user(self, UserPoolId, Username):  # noqa: N803 (boto3 signature)
        if Username in self.deleted:
            raise ClientError({"Error": {"Code": "UserNotFoundException", "Message": "gone"}}, "AdminDeleteUser")
        self.deleted.append(Username)


class FakeSes:
    """Stands in for the SES v2 client: records emails; `fail` holds error codes to raise next."""

    def __init__(self):
        self.sent: list[dict] = []
        self.fail: list[str] = []

    def send_email(self, **kwargs):
        if self.fail:
            raise ClientError({"Error": {"Code": self.fail.pop(0), "Message": "test failure"}}, "SendEmail")
        self.sent.append(kwargs)
        return {"MessageId": f"msg-{len(self.sent)}"}

    def to(self, address: str) -> list[dict]:
        return [m for m in self.sent if m["Destination"]["ToAddresses"] == [address]]

    def kinds_to(self, address: str) -> list[str]:
        return [m["Content"]["Template"]["TemplateName"].split("-", 2)[2] for m in self.to(address)]


def stream_record(item: dict, seq: int) -> dict:
    return {"eventID": f"e{seq}", "eventName": "INSERT", "dynamodb": {
        "Keys": {"PK": {"S": item["PK"]}, "SK": {"S": item["SK"]}},
        "NewImage": {k: _ser.serialize(db.to_dynamo(v)) for k, v in item.items()},
        "SequenceNumber": str(seq)}}


def route_new_events(bb, exchange_id: str) -> dict:
    """Feed EVT# items not yet seen through the router, as the stream would."""
    new = [e for e in items(exchange_id, "EVT#") if e["SK"] not in bb.routed]
    bb.routed |= {e["SK"] for e in new}
    return ROUTER.handler({"Records": [stream_record(e, i) for i, e in enumerate(new)]}, FakeContext())


def receive_all(bb, url) -> list[dict]:
    out = []
    while True:
        msgs = bb.sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10,
                                      AttributeNames=["All"]).get("Messages", [])
        if not msgs:
            return out
        for m in msgs:
            out.append(m)
            bb.sqs.delete_message(QueueUrl=url, ReceiptHandle=m["ReceiptHandle"])


def run_engine(bodies: list[str]) -> None:
    for b in bodies:  # BatchSize 1, like the real event source mapping
        ENGINE.handler({"Records": [{"body": b}]}, FakeContext())


def pump(bb, exchange_id: str, rounds: int = 8) -> None:
    """Route events and run the engine until nothing new happens."""
    for _ in range(rounds):
        route_new_events(bb, exchange_id)
        msgs = receive_all(bb, bb.engine_url)
        if not msgs:
            return
        run_engine([m["Body"] for m in msgs])


def schedule_names(bb, exchange_id: str | None = None) -> list[str]:
    resp = bb.sch.list_schedules(GroupName=GROUP)
    names = sorted(s["Name"] for s in resp["Schedules"])
    if exchange_id:
        names = [n.removeprefix(f"ex-{exchange_id}-") for n in names if n.startswith(f"ex-{exchange_id}-")]
    return names


def fire(bb, exchange_id: str, kind: str) -> None:
    """Deliver what the schedule `ex-<id>-<kind>` would send, then let the pipeline settle."""
    s = bb.sch.get_schedule(Name=schedules.name(exchange_id, kind), GroupName=GROUP)
    run_engine([s["Target"]["Input"]])
    pump(bb, exchange_id)


def at(iso: str, minutes: int = 0) -> None:
    clock.set_now(clock.parse(iso) + timedelta(minutes=minutes))


def setup_exchange(bb, active: int, joined_only: int = 0, **overrides) -> dict:
    """Organizer 'org' (participating) + active-1 confirmed users a0.. + joined-only users j0.."""
    make_user("org")
    ex = create_exchange("org", **overrides)
    for i in range(active - 1):
        make_user(f"a{i}")
        join_and_confirm(f"a{i}", ex)
    for i in range(joined_only):
        make_user(f"j{i}")
        status, body, _ = join(f"j{i}", ex["inviteCode"])
        assert status == 201, body
    pump(bb, ex["id"])
    return ex


# ---------------------------------------------------------------- notifications (Phase 6)
def route_notifications(bb, user_ids) -> dict:
    """Feed NOTIF# items not yet seen (for these users) through the router, as the stream would."""
    new = []
    for u in user_ids:
        for n in db.query_prefix(keys.user_pk(u), "NOTIF#", consistent=True)[0]:
            if (n["PK"], n["SK"]) not in bb.routed_notifs:
                bb.routed_notifs.add((n["PK"], n["SK"]))
                new.append(n)
    return ROUTER.handler({"Records": [stream_record(n, i) for i, n in enumerate(new)]}, FakeContext())


def run_notifier(bb) -> int:
    """One notifier pass over the notify queue (batch 10). Failed messages stay for SQS to retry."""
    msgs = bb.sqs.receive_message(QueueUrl=bb.notify_url, MaxNumberOfMessages=10).get("Messages", [])
    if not msgs:
        return 0
    resp = NOTIFIER.handler({"Records": [{"messageId": m["MessageId"], "body": m["Body"],
                                          "eventSource": "aws:sqs"} for m in msgs]}, FakeContext())
    failed = {f["itemIdentifier"] for f in resp["batchItemFailures"]}
    for m in msgs:
        if m["MessageId"] not in failed:
            bb.sqs.delete_message(QueueUrl=bb.notify_url, ReceiptHandle=m["ReceiptHandle"])
    return len(msgs)


def deliver(bb, user_ids, passes: int = 10) -> None:
    route_notifications(bb, user_ids)
    for _ in range(passes):
        if not run_notifier(bb):
            return


def notifications(user_id: str) -> list[dict]:
    return db.query_prefix(keys.user_pk(user_id), "NOTIF#", consistent=True)[0]


# ---------------------------------------------------------------- user-scoped events (Phase 7)
def route_user_events(bb, user_id: str) -> None:
    """Route the user's own EVT# items (e.g. ACCOUNT_DELETION) and run the engine on them."""
    new = [e for e in db.query_prefix(keys.user_pk(user_id), "EVT#", consistent=True)[0]
           if (e["PK"], e["SK"]) not in bb.routed_notifs]
    bb.routed_notifs.update((e["PK"], e["SK"]) for e in new)
    ROUTER.handler({"Records": [stream_record(e, i) for i, e in enumerate(new)]}, FakeContext())
    run_engine([m["Body"] for m in receive_all(bb, bb.engine_url)])
