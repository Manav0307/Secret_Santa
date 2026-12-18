"""fn-exchange-engine: the serialized per-exchange workflow engine (design §5.1).

Triggered by the engine FIFO queue (BatchSize 1, MessageGroupId = exchangeId), so messages for
one exchange are processed strictly one at a time and in order. Every handler re-reads META with
a consistent read and checks status and deadlines itself, so a duplicate, late or stale message
changes nothing.

Message shapes:
  from fn-stream-router: {"type", "exchangeId" | "userId", "payload", "correlationId", "dedupId"}
  from a schedule/sweep: {"type", "exchangeId", "kind", "deadline"}
"""

import json
from datetime import timedelta

from aws_lambda_powertools import Tracer

from santa import audit, clock, config, db, keys, schedules
from santa import state_machine as sm
from santa.errors import AlreadyExists, InvalidPhase, VersionConflict
from santa.log import get_logger

logger = get_logger()
tracer = Tracer()

MIN_PARTICIPANTS = 3
COUNTED = ("joined", "active")

# Implemented in later phases: acknowledged (never retried into the DLQ) until then.
NOT_YET_IMPLEMENTED = {
    "PARTICIPANT_WITHDREW", "PLANNING_DEADLINE", "COMPLETE_DEADLINE",  # Phase 4
    "ROUND_RESPONSE", "ROUND_EXPIRED", "SOLVER_RETRY",                 # Phase 5
    "NOTIFY_ALL", "REMINDER",                                          # Phase 6
    "ACCOUNT_DELETION",                                                # Phase 7
}


# ---------------------------------------------------------------- helpers
def _meta(exchange_id: str) -> dict | None:
    return db.get(keys.ex_pk(exchange_id), keys.META, consistent=True)


def _participants(exchange_id: str) -> list[dict]:
    out, start = [], None
    while True:
        page, start = db.query_prefix(keys.ex_pk(exchange_id), "PART#", consistent=True, start_key=start)
        out += page
        if not start:
            return out


def _try(items: list[dict]) -> bool:
    """Run a transaction; False if one of its conditions failed (already done by an earlier run)."""
    try:
        db.transact(items)
        return True
    except (InvalidPhase, VersionConflict, AlreadyExists):  # AlreadyExists = default on_fail
        return False


# ---------------------------------------------------------------- SCHEDULE_SYNC (§5.4)
def on_schedule_sync(meta: dict, msg: dict) -> None:
    if sm.is_terminal(meta["status"]):
        schedules.delete_all(meta["exchangeId"])
        return
    result = schedules.sync(meta)
    logger.info("schedules synced", extra={"result": result})


# ---------------------------------------------------------------- REGISTRATION_DEADLINE (§4)
def _expire(exchange_id: str, part: dict) -> bool:
    """joined (never confirmed) -> expired, releasing the per-user counter. Safe to repeat."""
    pk = keys.ex_pk(exchange_id)
    return _try([
        db.update(pk, keys.part_sk(part["participantId"]), "SET #s = :expired, expiredAt = :now",
                  condition="#s = :joined", names={"#s": "status"},
                  values={":expired": "expired", ":joined": "joined", ":now": clock.now_iso()}),
        db.update(pk, keys.META, "ADD joinedCount :m1", values={":m1": -1}),
        db.update(keys.user_pk(part["userId"]), keys.PROFILE, "ADD participatingActive :m1",
                  condition="participatingActive > :zero", values={":m1": -1, ":zero": 0}),
    ])


def on_registration_deadline(meta: dict, msg: dict) -> None:
    exchange_id = meta["exchangeId"]
    if meta["status"] != sm.REGISTRATION or meta["registrationDeadline"] > clock.now_iso():
        logger.info("registration deadline: nothing to do", extra={"status": meta["status"]})
        return

    parts = _participants(exchange_id)
    expired = sum(_expire(exchange_id, p) for p in parts if p.get("status") == "joined")
    active = sum(1 for p in parts if p.get("status") == "active")

    meta = _meta(exchange_id)  # fresh version after the expiry updates
    if active >= MIN_PARTICIPANTS:
        ok = _try(sm.transition(meta, sm.PLANNING, reason="REGISTRATION_CLOSED",
                                correlation_id=msg.get("correlationId")))
        logger.info("registration closed", extra={"active": active, "expired": expired, "applied": ok})
        meta = _meta(exchange_id)
        if ok and meta.get("drawAutoStartAt", "~") <= clock.now_iso():  # drawAutoStartHours = 0
            on_draw_autostart(meta, msg)
    else:
        ok = _try(sm.transition(meta, sm.DISMISSED, reason="NOT_ENOUGH_PARTICIPANTS",
                                correlation_id=msg.get("correlationId")))
        logger.info("exchange dismissed", extra={"active": active, "expired": expired, "applied": ok})


# ---------------------------------------------------------------- DRAW_AUTOSTART (§5.4)
def on_draw_autostart(meta: dict, msg: dict) -> None:
    exchange_id = meta["exchangeId"]
    if (meta["status"] != sm.PLANNING or meta.get("drawRequestedAt")
            or meta.get("drawAutoStartAt", "~") > clock.now_iso()):
        logger.info("draw auto-start: nothing to do", extra={"status": meta["status"]})
        return
    now = clock.now_iso()
    sets = {"drawRequestedAt": now, "drawRequestedBy": "auto", "updatedAt": now,
            **keys.gsi2_sched(sm.PLANNING, meta["planningDeadline"], exchange_id)}
    names = {f"#a{i}": k for i, k in enumerate(sets)}
    values = {f":a{i}": v for i, v in enumerate(sets.values())}
    ok = _try([
        db.update(keys.ex_pk(exchange_id), keys.META,
                  "SET " + ", ".join(f"#a{i} = :a{i}" for i in range(len(sets))) + " ADD #v :one",
                  condition="#st = :planning AND #v = :ver AND attribute_not_exists(drawRequestedAt)",
                  names={**names, "#st": "status", "#v": "version"},
                  values={**values, ":planning": sm.PLANNING, ":ver": int(meta["version"]), ":one": 1}),
        db.put(audit.audit_item(exchange_id, "DRAW_REQUESTED", None, {"mode": "auto"})),
    ])
    if ok:
        run_draw_requested(_meta(exchange_id), msg)


def run_draw_requested(meta: dict, msg: dict) -> None:
    """The draw itself arrives in Phase 4."""
    logger.info("draw requested (draw engine not yet implemented)", extra={"status": meta["status"]})


def on_draw_requested(meta: dict, msg: dict) -> None:
    if meta["status"] == sm.PLANNING and meta.get("drawRequestedAt"):
        run_draw_requested(meta, msg)


# ---------------------------------------------------------------- EXCHANGE_TERMINATED (§3.2, §4)
def _release_participant(exchange_id: str, part: dict) -> bool:
    pk = keys.ex_pk(exchange_id)
    return _try([
        db.update(pk, keys.part_sk(part["participantId"]), "SET counterReleasedAt = :now",
                  condition="#s IN (:j, :a) AND attribute_not_exists(counterReleasedAt)",
                  names={"#s": "status"}, values={":now": clock.now_iso(), ":j": "joined", ":a": "active"}),
        db.update(keys.user_pk(part["userId"]), keys.PROFILE, "ADD participatingActive :m1",
                  condition="participatingActive > :zero", values={":m1": -1, ":zero": 0}),
    ])


def on_terminated(meta: dict, msg: dict) -> None:
    exchange_id = meta["exchangeId"]
    if not sm.is_terminal(meta["status"]):
        logger.warning("EXCHANGE_TERMINATED for a non-terminal exchange; ignored", extra={"status": meta["status"]})
        return
    deleted = schedules.delete_all(exchange_id)

    released = 0
    if not meta.get("countersReleased"):
        released = sum(_release_participant(exchange_id, p) for p in _participants(exchange_id)
                       if p.get("status") in COUNTED and not p.get("counterReleasedAt"))
        _try([
            db.update(keys.ex_pk(exchange_id), keys.META, "SET countersReleased = :t, countersReleasedAt = :now",
                      condition="attribute_not_exists(countersReleased)",
                      values={":t": True, ":now": clock.now_iso()}),
            db.update(keys.user_pk(meta["organizerId"]), keys.PROFILE, "ADD organizedActive :m1",
                      condition="organizedActive > :zero", values={":m1": -1, ":zero": 0}),
        ])

    if meta.get("GSI2PK") != keys.PURGE:  # normally already set by state_machine.transition
        purge_at = meta.get("purgeAt") or clock.iso(
            clock.parse(meta.get("terminalAt") or clock.now_iso()) + timedelta(days=config.PURGE_AFTER_DAYS))
        db.table().update_item(Key={"PK": keys.ex_pk(exchange_id), "SK": keys.META},
                               UpdateExpression="SET GSI2PK = :pk, GSI2SK = :sk",
                               ExpressionAttributeValues={":pk": keys.PURGE, ":sk": f"{purge_at}#{exchange_id}"})
    logger.info("exchange terminated: cleaned up",
                extra={"schedulesDeleted": deleted, "participantsReleased": released})


# ---------------------------------------------------------------- dispatch
HANDLERS = {
    "SCHEDULE_SYNC": on_schedule_sync,
    "REGISTRATION_DEADLINE": on_registration_deadline,
    "DRAW_AUTOSTART": on_draw_autostart,
    "DRAW_REQUESTED": on_draw_requested,
}


def handle(msg: dict) -> None:
    msg_type = msg.get("type")
    exchange_id = msg.get("exchangeId")
    logger.append_keys(correlationId=msg.get("correlationId"), exchangeId=exchange_id, messageType=msg_type)

    if msg_type in NOT_YET_IMPLEMENTED:
        logger.info("message type not yet implemented; acknowledged")
        return
    if not exchange_id:
        logger.error("message without exchangeId; dropped")
        return
    meta = _meta(exchange_id)
    if meta is None:
        logger.warning("exchange not found (purged?); dropped")
        return
    if msg_type == "EXCHANGE_TERMINATED":
        on_terminated(meta, msg)  # runs even though the exchange is terminal
        return
    handler_fn = HANDLERS.get(msg_type)
    if handler_fn is None:
        logger.error("unknown message type; dropped")
        return
    if sm.is_terminal(meta["status"]) and msg_type != "SCHEDULE_SYNC":
        logger.info("exchange is terminal; message ignored", extra={"status": meta["status"]})
        return
    handler_fn(meta, msg)


@logger.inject_lambda_context(clear_state=True)
@tracer.capture_lambda_handler
def handler(event, context):
    for record in event.get("Records", []):
        try:
            msg = json.loads(record["body"])
        except (KeyError, ValueError):
            logger.error("malformed message body; dropped")
            continue
        handle(msg)  # an exception fails the message: SQS retries it, then sends it to the DLQ
    return {"batchItemFailures": []}
