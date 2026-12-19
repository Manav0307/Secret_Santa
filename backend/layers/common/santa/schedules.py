"""Per-exchange EventBridge Scheduler one-time schedules (design §5.4, corrections C3/C4).

Each schedule is named `ex-<exchangeId>-<kind>` and, when it fires, sends a deadline message
straight to the engine FIFO queue (MessageGroupId = exchangeId), so deadlines are processed in
order with withdrawals and redraws. The 5-minute sweep sends the *same* message body for overdue
deadlines; the queue's content-based deduplication then drops the duplicate.
"""

import json
from datetime import timedelta

from botocore.exceptions import ClientError

from santa import aws, clock, config
from santa import state_machine as sm

REGISTRATION_CLOSE = "registration_close"
DRAW_AUTOSTART = "draw_autostart"
PLANNING_CLOSE = "planning_close"
COMPLETE = "complete"

KIND_TO_TYPE = {
    REGISTRATION_CLOSE: "REGISTRATION_DEADLINE",
    DRAW_AUTOSTART: "DRAW_AUTOSTART",
    PLANNING_CLOSE: "PLANNING_DEADLINE",
    COMPLETE: "COMPLETE_DEADLINE",
}
# A deadline this close (or already past) is sent to the queue right away instead of scheduled.
SEND_NOW_WITHIN = timedelta(seconds=5)


SOLVER_RETRY = "solver-retry"  # Phase 5: one-off, after a solver timeout

# Phase 6 reminders (design §5.4): handled by the engine's REMINDER handler, which re-checks state.
REMIND_REGISTRATION = "remind-registration"
REMIND_DRAW = "remind-draw"
REMIND_FINALIZE = "remind-finalize"
REMIND_EXCHANGE = "remind-exchange"
REMINDERS = (REMIND_REGISTRATION, REMIND_DRAW, REMIND_FINALIZE, REMIND_EXCHANGE)


def consent_reminder_kind(cycle: int, rnd: int) -> str:
    return f"remind-consent-{int(cycle):04d}-{int(rnd):04d}"


def round_expire_kind(cycle: int, rnd: int) -> str:
    return f"round-{int(cycle):04d}-{int(rnd):04d}-expire"


def kind_type(kind: str) -> str:
    if kind in KIND_TO_TYPE:
        return KIND_TO_TYPE[kind]
    if kind == SOLVER_RETRY:
        return "SOLVER_RETRY"
    if kind.startswith("remind-"):
        return "REMINDER"
    if kind.startswith("round-") and kind.endswith("-expire"):
        return "ROUND_EXPIRED"
    raise ValueError(f"unknown schedule kind {kind}")


def name(exchange_id: str, kind: str) -> str:
    return f"ex-{exchange_id}-{kind}"


def deadline_message(exchange_id: str, kind: str, at_iso: str) -> str:
    """Canonical JSON, identical for the schedule and the sweep (content-based dedup)."""
    return json.dumps({"type": kind_type(kind), "exchangeId": exchange_id, "kind": kind, "deadline": at_iso},
                      sort_keys=True, separators=(",", ":"))


def desired(meta: dict) -> list[tuple[str, str]]:
    """The (kind, at) schedules an exchange needs in its current state."""
    status = meta["status"]
    if sm.is_terminal(status):
        return []
    out: list[tuple[str, str]] = []
    auto_pending = not meta.get("drawRequestedAt") and meta.get("drawAutoStartAt")
    if status == sm.REGISTRATION:
        out.append((REGISTRATION_CLOSE, meta["registrationDeadline"]))
        # With drawAutoStartHours = 0 the registration-close handler starts the draw itself.
        if auto_pending and meta["drawAutoStartAt"] > meta["registrationDeadline"]:
            out.append((DRAW_AUTOSTART, meta["drawAutoStartAt"]))
    elif status == sm.PLANNING and auto_pending:
        out.append((DRAW_AUTOSTART, meta["drawAutoStartAt"]))
    if status != sm.FINALIZED:
        out.append((PLANNING_CLOSE, meta["planningDeadline"]))
    out.append((COMPLETE, sm.complete_at(meta)))
    return out + _reminders(meta, auto_pending)


def _before(iso: str, which: str) -> str:
    return clock.iso(clock.parse(iso) - timedelta(hours=config.REMINDER_OFFSET_HOURS[which]))


def _reminders(meta: dict, auto_pending) -> list[tuple[str, str]]:
    """Reminders still ahead (a reminder whose time has passed is never sent late)."""
    status, now = meta["status"], clock.now_iso()
    reg, plan = meta["registrationDeadline"], meta["planningDeadline"]
    out = []
    if status == sm.REGISTRATION:
        out.append((REMIND_REGISTRATION, _before(reg, "registration"), ""))
    if status in (sm.REGISTRATION, sm.PLANNING) and auto_pending and meta["drawAutoStartAt"] > reg:
        out.append((REMIND_DRAW, _before(meta["drawAutoStartAt"], "draw"), reg))
    if status in (sm.REGISTRATION, sm.PLANNING, sm.DRAW_READY, sm.RESOLUTION_PENDING):
        out.append((REMIND_FINALIZE, _before(plan, "finalize"), reg))
    out.append((REMIND_EXCHANGE, _before(meta["exchangeAt"], "exchange"), plan))
    # a reminder must be in the future and after the phase it belongs to has started
    return [(kind, at) for kind, at, not_before in out if at > now and at > not_before]


def send_now(exchange_id: str, body: str, dedup_id: str | None = None) -> None:
    kwargs = {"QueueUrl": config.ENGINE_QUEUE_URL, "MessageBody": body, "MessageGroupId": exchange_id}
    if dedup_id:
        kwargs["MessageDeduplicationId"] = dedup_id
    aws.sqs().send_message(**kwargs)


def upsert(exchange_id: str, kind: str, at_iso: str) -> str:
    """Create or update one schedule. Returns 'scheduled' or 'sent' (deadline already due)."""
    body = deadline_message(exchange_id, kind, at_iso)
    at = clock.parse(at_iso)
    if at <= clock.now() + SEND_NOW_WITHIN:
        send_now(exchange_id, body)
        return "sent"
    params = {
        "Name": name(exchange_id, kind),
        "GroupName": config.SCHEDULE_GROUP,
        "ScheduleExpression": f"at({at.strftime('%Y-%m-%dT%H:%M:%S')})",
        "ScheduleExpressionTimezone": "UTC",
        "FlexibleTimeWindow": {"Mode": "OFF"},
        "ActionAfterCompletion": "DELETE",
        "State": "ENABLED",
        "Target": {
            "Arn": config.ENGINE_QUEUE_ARN,
            "RoleArn": config.SCHEDULER_ROLE_ARN,
            "Input": body,
            "SqsParameters": {"MessageGroupId": exchange_id},
            "RetryPolicy": {"MaximumEventAgeInSeconds": 86400, "MaximumRetryAttempts": 185},
        },
    }
    try:
        aws.scheduler().create_schedule(**params)
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConflictException":
            raise
        aws.scheduler().update_schedule(**params)
    return "scheduled"


MANAGED = (REGISTRATION_CLOSE, DRAW_AUTOSTART, PLANNING_CLOSE, COMPLETE, *REMINDERS)  # kinds sync() owns


def delete(exchange_id: str, kind: str) -> bool:
    try:
        aws.scheduler().delete_schedule(Name=name(exchange_id, kind), GroupName=config.SCHEDULE_GROUP)
        return True
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ResourceNotFoundException":
            raise
        return False


def sync(meta: dict) -> dict[str, str]:
    """Bring the exchange's schedules in line with its current status and dates.

    Schedules of a managed kind that are no longer needed (e.g. draw auto-start set to 0 h)
    are deleted.
    """
    wanted = desired(meta)
    result = {kind: upsert(meta["exchangeId"], kind, at) for kind, at in wanted}
    for kind in MANAGED:
        if kind not in result and delete(meta["exchangeId"], kind):
            result[kind] = "deleted"
    return result


def delete_all(exchange_id: str) -> int:
    """Delete every remaining `ex-<id>-*` schedule. Safe to repeat."""
    prefix, names, token = f"ex-{exchange_id}-", [], None
    while True:  # list everything first, then delete (deleting while paging can skip entries)
        kwargs = {"GroupName": config.SCHEDULE_GROUP, "NamePrefix": prefix}
        if token:
            kwargs["NextToken"] = token
        resp = aws.scheduler().list_schedules(**kwargs)
        names += [s["Name"] for s in resp.get("Schedules", [])]
        token = resp.get("NextToken")
        if not token:
            break
    deleted = 0
    for schedule_name in names:
        try:
            aws.scheduler().delete_schedule(Name=schedule_name, GroupName=config.SCHEDULE_GROUP)
            deleted += 1
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "ResourceNotFoundException":
                raise
    return deleted
