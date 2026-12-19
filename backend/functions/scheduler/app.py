"""fn-scheduler: safety-net sweep and daily jobs (design §5.4).

* `{"job": "sweep"}` (every 5 minutes): finds exchanges whose next deadline has passed through
  GSI2 (`SCHED#<status>`, `GSI2SK <= "<now>#~"`) and sends the deadline message to the engine
  queue. The body is byte-for-byte the one the EventBridge schedule sends, so the queue's
  content-based deduplication drops the copy when both fire; the engine ignores late duplicates.
* `{"job": "daily"}` (03:00 UTC): resets `inviteRotationsToday` on exchanges in registration, and
  queues a `PURGE_EXCHANGE` message for every terminal exchange whose 90-day retention ended
  (GSI2 `PURGE`, `purgeAt <= now`). The engine deletes the data: it already may touch ASSIGN#
  items, so no extra permission is needed here.
"""

import json

from aws_lambda_powertools import Tracer

from santa import aws, clock, config, db, draws, keys, schedules
from santa import state_machine as sm
from santa.log import get_logger

logger = get_logger()
tracer = Tracer()


def _due(status: str, until: str) -> list[tuple[str, str]]:
    """(exchangeId, deadline) for every exchange in `status` whose GSI2 deadline is <= until."""
    out, start = [], None
    while True:
        kwargs = {
            "IndexName": "GSI2",
            "KeyConditionExpression": "GSI2PK = :pk AND GSI2SK <= :until",
            "ExpressionAttributeValues": {":pk": f"SCHED#{status}", ":until": f"{until}#~"},
        }
        if start:
            kwargs["ExclusiveStartKey"] = start
        resp = db.table().query(**kwargs)
        for item in resp.get("Items", []):
            deadline, _, exchange_id = item["GSI2SK"].rpartition("#")
            out.append((exchange_id, deadline))
        start = resp.get("LastEvaluatedKey")
        if not start:
            return out


def _kind(status: str, exchange_id: str, deadline: str) -> str | None:
    if status == sm.REGISTRATION:
        return schedules.REGISTRATION_CLOSE
    if status == sm.PLANNING:
        meta = db.get(keys.ex_pk(exchange_id), keys.META, consistent=False) or {}
        if not meta.get("drawRequestedAt") and meta.get("drawAutoStartAt") == deadline:
            return schedules.DRAW_AUTOSTART
        return schedules.PLANNING_CLOSE
    if status == sm.RESOLUTION_PENDING:
        meta = db.get(keys.ex_pk(exchange_id), keys.META, consistent=False) or {}
        if meta.get("activeRound") and meta.get("activeRoundExpiresAt") == deadline:
            return schedules.round_expire_kind(meta["activeCycle"], meta["activeRound"])
        return schedules.PLANNING_CLOSE
    if status == sm.DRAW_READY:
        return schedules.PLANNING_CLOSE
    if status == sm.FINALIZED:
        return schedules.COMPLETE
    return None


def sweep() -> int:
    now = clock.now_iso()
    sent = 0
    for status in sm.NON_TERMINAL:
        for exchange_id, deadline in _due(status, now):
            kind = _kind(status, exchange_id, deadline)
            if kind:
                schedules.send_now(exchange_id, schedules.deadline_message(exchange_id, kind, deadline))
                sent += 1
                logger.info("overdue deadline sent", extra={"exchangeId": exchange_id, "kind": kind})
    return sent


def cleanup_staging() -> int:
    """Delete draws left in 'staging' for over an hour by a crashed engine run (design §5.4, §7.5).

    Staged draws are never read (readers follow META.currentDrawVersion), so this is housekeeping.
    This role may only *delete* ASSIGN# items (see AssignmentCleanupFencePolicy).
    """
    cleaned = 0
    for status in (sm.PLANNING, sm.DRAW_READY, sm.RESOLUTION_PENDING):
        exchange_ids = [ex_id for ex_id, _ in _due(status, "~")]
        metas = db.batch_get([(keys.ex_pk(x), keys.META) for x in exchange_ids], consistent=False)
        for meta in metas.values():
            nxt = int(meta.get("nextDrawVersion") or 1)
            draw = db.get(meta["PK"], keys.draw_sk(nxt), consistent=False)
            if not draw or not draws.staging_is_abandoned(draw):
                continue
            for pid in draw.get("participantIds", []):
                db.table().delete_item(Key={"PK": keys.assign_pk(meta["exchangeId"], pid), "SK": keys.draw_sk(nxt)})
            db.table().delete_item(Key={"PK": meta["PK"], "SK": keys.draw_sk(nxt)},
                                   ConditionExpression="#s = :staging", ExpressionAttributeNames={"#s": "status"},
                                   ExpressionAttributeValues={":staging": "staging"})
            cleaned += 1
            logger.info("abandoned staging draw deleted", extra={"exchangeId": meta["exchangeId"],
                                                                  "drawVersion": nxt})
    return cleaned


def queue_purges() -> int:
    """One PURGE_EXCHANGE message per exchange past its retention (design §5.4)."""
    now, queued, start = clock.now_iso(), 0, None
    while True:
        kwargs = {"IndexName": "GSI2", "KeyConditionExpression": "GSI2PK = :pk AND GSI2SK <= :until",
                  "ExpressionAttributeValues": {":pk": keys.PURGE, ":until": f"{now}#~"}}
        if start:
            kwargs["ExclusiveStartKey"] = start
        resp = db.table().query(**kwargs)
        for item in resp.get("Items", []):
            purge_at, _, exchange_id = item["GSI2SK"].rpartition("#")
            aws.sqs().send_message(
                QueueUrl=config.ENGINE_QUEUE_URL, MessageGroupId=exchange_id,
                MessageDeduplicationId=f"{exchange_id}-purge",
                MessageBody=json.dumps({"type": "PURGE_EXCHANGE", "exchangeId": exchange_id, "purgeAt": purge_at},
                                       sort_keys=True, separators=(",", ":")))
            queued += 1
        start = resp.get("LastEvaluatedKey")
        if not start:
            return queued


def reset_invite_counters() -> int:
    reset = 0
    for exchange_id, _ in _due(sm.REGISTRATION, "~"):  # every exchange in registration
        try:
            db.table().update_item(
                Key={"PK": keys.ex_pk(exchange_id), "SK": keys.META},
                UpdateExpression="SET inviteRotationsToday = :zero",
                ConditionExpression="#s = :reg AND inviteRotationsToday > :zero",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":zero": 0, ":reg": sm.REGISTRATION},
            )
            reset += 1
        except Exception as exc:
            if not db.is_conditional_failure(exc):
                raise
    return reset


@logger.inject_lambda_context(clear_state=True)
@tracer.capture_lambda_handler
def handler(event, context):
    job = (event or {}).get("job", "sweep")
    if job == "daily":
        result = {"job": job, "inviteCountersReset": reset_invite_counters(), "purgesQueued": queue_purges()}
    else:
        result = {"job": "sweep", "sent": sweep(), "stagingCleaned": cleanup_staging()}
    logger.info("scheduler run done", extra=result)
    return result
