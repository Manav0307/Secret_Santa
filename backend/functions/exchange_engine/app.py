"""fn-exchange-engine: the serialized per-exchange workflow engine (design §5.1).

Triggered by the engine FIFO queue (BatchSize 1, MessageGroupId = exchangeId), so messages for
one exchange are processed strictly one at a time and in order. Every handler re-reads META with
a consistent read and checks status and deadlines itself, so a duplicate, late or stale message
changes nothing.

Message shapes:
  from fn-stream-router: {"type", "exchangeId" | "userId", "payload", "correlationId", "dedupId"}
  from a schedule/sweep: {"type", "exchangeId", "kind", "deadline"}

Privacy: assignments are only written here (and read by fn-api-wishlist for the caller's own
participant). Solver input/output and assignments are never logged, only counts and timings.
"""

import json
from datetime import timedelta

from aws_lambda_powertools import Tracer

from santa import audit, aws, clock, config, db, draws, events, keys, metrics, schedules
from santa import state_machine as sm
from santa.errors import AlreadyExists, DrawInvalid, InvalidPhase, VersionConflict
from santa.log import get_logger

logger = get_logger()
tracer = Tracer()
metrics_ = metrics.get_metrics()

COUNTED = ("joined", "active")
PLANNING_STATUSES = (sm.PLANNING, sm.DRAW_READY, sm.RESOLUTION_PENDING)
MAX_COMMIT_ATTEMPTS = 3

# Implemented in later phases: acknowledged (never retried into the DLQ) until then.
NOT_YET_IMPLEMENTED = {
    "ROUND_RESPONSE", "ROUND_EXPIRED", "SOLVER_RETRY",  # Phase 5
    "NOTIFY_ALL", "REMINDER",                           # Phase 6
    "ACCOUNT_DELETION",                                 # Phase 7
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
    except (InvalidPhase, VersionConflict, AlreadyExists, DrawInvalid):  # AlreadyExists = default on_fail
        return False


def _dismiss(meta: dict, reason: str, msg: dict) -> bool:
    ok = _try(sm.transition(meta, sm.DISMISSED, reason=reason, correlation_id=msg.get("correlationId")))
    logger.info("exchange dismissed", extra={"reason": reason, "applied": ok})
    return ok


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
    if active < draws.MIN_PARTICIPANTS:
        _dismiss(meta, "NOT_ENOUGH_PARTICIPANTS", msg)
        return
    ok = _try(sm.transition(meta, sm.PLANNING, reason="REGISTRATION_CLOSED",
                            correlation_id=msg.get("correlationId")))
    logger.info("registration closed", extra={"active": active, "expired": expired, "applied": ok})
    meta = _meta(exchange_id)
    if ok and meta.get("drawAutoStartAt", "~") <= clock.now_iso():  # drawAutoStartHours = 0
        on_draw_autostart(meta, msg)


# ---------------------------------------------------------------- DRAW_AUTOSTART / DRAW_REQUESTED
def on_draw_autostart(meta: dict, msg: dict) -> None:
    if (meta["status"] != sm.PLANNING or meta.get("drawRequestedAt")
            or meta.get("drawAutoStartAt", "~") > clock.now_iso()):
        logger.info("draw auto-start: nothing to do", extra={"status": meta["status"]})
        return
    # Same as the organizer's POST /draw: mark requested + EVT DRAW_REQUESTED, which runs the draw.
    ok = _try(draws.request_draw_items(meta, requested_by="auto", actor_user_id=None,
                                       correlation_id=msg.get("correlationId")))
    logger.info("draw auto-started", extra={"applied": ok})


def on_draw_requested(meta: dict, msg: dict) -> None:
    if meta["status"] != sm.PLANNING or not meta.get("drawRequestedAt") or int(meta.get("currentDrawVersion", 0)):
        logger.info("draw request: nothing to do", extra={"status": meta["status"]})
        return
    run_draw(meta, msg, mode="initial")


# ---------------------------------------------------------------- run_draw (§5.1, §7.5)
def solve(payload: dict) -> dict:
    resp = aws.lambda_().invoke(FunctionName=config.SOLVER_FUNCTION_NAME, InvocationType="RequestResponse",
                                Payload=json.dumps(payload).encode())
    body = json.loads(resp["Payload"].read() or b"{}")
    if resp.get("FunctionError") or body.get("status") not in ("OPTIMAL", "INFEASIBLE"):
        raise RuntimeError(f"solver failed: {resp.get('FunctionError') or body.get('error') or body.get('status')}")
    return body


def _previous_mapping(exchange_id: str, draw: dict | None) -> dict[str, str]:
    if not draw:
        return {}
    v = int(draw["drawVersion"])
    found = db.batch_get([(keys.assign_pk(exchange_id, pid), keys.draw_sk(v)) for pid in draw["participantIds"]])
    return {item["PK"].rsplit("#", 1)[1]: item["recipientPid"] for item in found.values()}


def _record_infeasible(meta: dict, pids: list[str], msg: dict) -> None:
    """Correction C9: no resolution yet (Phase 5). Record the outcome and stay in the current phase."""
    exchange_id, now = meta["exchangeId"], clock.now_iso()
    _try([
        db.update(keys.ex_pk(exchange_id), keys.META,
                  "SET lastDrawOutcome = :o, lastDrawAttemptAt = :now ADD #v :one",
                  condition="#v = :ver", names={"#v": "version"},
                  values={":o": "INFEASIBLE", ":now": now, ":one": 1, ":ver": int(meta["version"])}),
        db.put(audit.audit_item(exchange_id, "DRAW_INFEASIBLE", None, {"participantCount": len(pids)})),
    ])
    metrics.count("DrawsInfeasible")
    logger.warning("draw infeasible: recorded (resolution arrives in Phase 5)", extra={"participants": len(pids)})


def _notify_givers(exchange_id: str, parts_by_pid: dict, givers: list[str], redraw: bool) -> None:
    kind = "assignment_changed" if redraw else "assignment_ready"
    title = "Your Secret Santa assignment changed" if redraw else "Your Secret Santa assignment is ready"
    body = "Open the app to see who you're buying for."  # never names the recipient (design §5.3)
    db.batch_write(puts=[events.notification(parts_by_pid[g]["userId"], kind, title, body, exchange_id=exchange_id,
                                             data={"exchangeId": exchange_id})
                         for g in givers])


def run_draw(meta: dict, msg: dict, *, mode: str) -> str:
    """Draw (initial) or minimum-change redraw. Returns OK, INFEASIBLE, DISMISSED, UNCHANGED or SKIPPED."""
    exchange_id = meta["exchangeId"]
    pk = keys.ex_pk(exchange_id)
    for _attempt in range(MAX_COMMIT_ATTEMPTS):
        if meta["status"] not in PLANNING_STATUSES:
            return "SKIPPED"
        parts = draws.active_participants(exchange_id)
        parts_by_pid = {p["participantId"]: p for p in parts}
        pids = sorted(parts_by_pid)
        if len(pids) < draws.MIN_PARTICIPANTS:
            _dismiss(meta, "NOT_ENOUGH_PARTICIPANTS", msg)
            return "DISMISSED"
        if meta["status"] == sm.RESOLUTION_PENDING:
            logger.info("resolution pending: redraw waits for Phase 5 resolution")
            return "SKIPPED"
        edges = draws.forbidden_edges(exchange_id, set(pids))
        p_hash, c_hash = draws.participant_set_hash(pids), draws.constraints_hash(edges)
        prev_draw = draws.current_draw(meta)
        if (prev_draw and prev_draw.get("status") == "provisional" and not meta.get("drawStale")
                and prev_draw.get("participantSetHash") == p_hash and prev_draw.get("constraintsHash") == c_hash):
            return "UNCHANGED"  # an earlier message already redrew for this participant set

        previous = _previous_mapping(exchange_id, prev_draw) if mode == "min_change" else {}
        result = solve({"mode": mode if previous else "initial", "participants": pids,
                        "forbiddenEdges": [list(e) for e in edges], "previous": previous})
        metrics.millis("SolverDurationMs", result.get("solveMs", 0))
        if result["status"] == "INFEASIBLE":
            _record_infeasible(meta, pids, msg)
            return "INFEASIBLE"
        assignment: dict[str, str] = result["assignment"]
        if set(assignment) != set(pids) or sorted(assignment.values()) != pids or any(
                g == r or (g, r) in set(edges) for g, r in assignment.items()):
            raise RuntimeError("solver returned an invalid assignment")  # never stage it

        cur, nxt = int(meta.get("currentDrawVersion") or 0), int(meta.get("nextDrawVersion") or 1)
        now = clock.now_iso()
        changed = [g for g in pids if previous.get(g) != assignment[g]]
        # 1. stage (not atomic, never read: readers only follow META.currentDrawVersion)
        db.batch_write(puts=[
            {"PK": pk, "SK": keys.draw_sk(nxt), "type": "DRAW", "drawVersion": nxt, "status": "staging",
             "trigger": "redraw" if cur else "initial", "participantSetHash": p_hash, "constraintsHash": c_hash,
             "participantCount": len(pids), "participantIds": pids, "changedCount": len(changed), "createdAt": now},
            *({"PK": keys.assign_pk(exchange_id, g), "SK": keys.draw_sk(nxt), "type": "ASSIGNMENT",
               "exchangeId": exchange_id, "recipientPid": assignment[g], "changedFromPrevious": g in changed}
              for g in pids),
        ])
        # 2. commit: pointer flip + statuses, one small transaction for any group size
        items = sm.transition(meta, sm.DRAW_READY, reason="REDRAW" if cur else "DRAW_CREATED",
                              correlation_id=msg.get("correlationId"),
                              extra_set={"currentDrawVersion": nxt, "nextDrawVersion": nxt + 1, "drawStale": False,
                                         "lastDrawOutcome": "OK", "lastDrawAttemptAt": now})
        items.append(db.update(pk, keys.draw_sk(nxt), "SET #s = :prov", condition="#s = :staging",
                               names={"#s": "status"}, values={":prov": "provisional", ":staging": "staging"}))
        if cur:
            items.append(db.update(pk, keys.draw_sk(cur), "SET #s = :sup, supersededAt = :now",
                                   condition="#s = :prov", names={"#s": "status"},
                                   values={":sup": "superseded", ":prov": "provisional", ":now": now}))
        items.append(db.put(audit.audit_item(exchange_id, "DRAW_CREATED", None,
                                             {"version": nxt, "participantCount": len(pids),
                                              "changedCount": len(changed) if cur else None})))
        if not _try(items):
            fresh = _meta(exchange_id)  # an API change landed meanwhile; retry on the fresh state
            if not fresh:
                return "SKIPPED"
            meta = fresh
            continue
        _notify_givers(exchange_id, parts_by_pid, changed if cur else pids, redraw=bool(cur))
        metrics.count("Redraws" if cur else "DrawsCreated")
        logger.info("draw committed", extra={"drawVersion": nxt, "participants": len(pids),
                                             "changed": len(changed), "mode": mode})
        return "OK"
    raise RuntimeError("draw commit kept conflicting; the message will be retried")


# ---------------------------------------------------------------- PARTICIPANT_WITHDREW (§3.3)
def on_participant_withdrew(meta: dict, msg: dict) -> None:
    if meta["status"] not in PLANNING_STATUSES:
        return
    if int(meta.get("currentDrawVersion") or 0) or meta.get("drawRequestedAt"):
        run_draw(meta, msg, mode="min_change")
        return
    # No draw yet: only the participant count matters.
    if len(draws.active_participants(meta["exchangeId"])) < draws.MIN_PARTICIPANTS:
        _dismiss(meta, "NOT_ENOUGH_PARTICIPANTS", msg)
    elif meta.get("drawStale"):
        _try([db.update(keys.ex_pk(meta["exchangeId"]), keys.META, "SET drawStale = :f",
                        condition="#v = :ver", names={"#v": "version"},
                        values={":f": False, ":ver": int(meta["version"])})])


# ---------------------------------------------------------------- PLANNING_DEADLINE (finalize_or_dismiss)
def _finalize(meta: dict, msg: dict) -> bool:
    try:
        items = draws.finalize_items(meta, actor_user_id=None, reason="AUTO_FINALIZED",
                                     correlation_id=msg.get("correlationId"))
    except (DrawInvalid, InvalidPhase):
        return False
    ok = _try(items)
    if ok:
        metrics.count("DrawsFinalized")
        logger.info("draw finalized automatically")
    return ok


def on_planning_deadline(meta: dict, msg: dict) -> None:
    exchange_id = meta["exchangeId"]
    if meta["status"] not in PLANNING_STATUSES or meta["planningDeadline"] > clock.now_iso():
        logger.info("planning deadline: nothing to do", extra={"status": meta["status"]})
        return
    if meta["status"] == sm.DRAW_READY:
        if _finalize(meta, msg):
            return
        # The draw is stale (a withdrawal is still being processed) or out of date: redraw once, then lock.
        if run_draw(meta, msg, mode="min_change") == "OK" and _finalize(_meta(exchange_id), msg):
            return
        meta = _meta(exchange_id)
        if sm.is_terminal(meta["status"]):
            return
    reason = "RESOLUTION_NOT_COMPLETED" if meta["status"] == sm.RESOLUTION_PENDING else "NO_VALID_DRAW"
    _dismiss(meta, reason, msg)


# ---------------------------------------------------------------- COMPLETE_DEADLINE
def on_complete_deadline(meta: dict, msg: dict) -> None:
    if meta["status"] != sm.FINALIZED or sm.complete_at(meta) > clock.now_iso():
        logger.info("complete deadline: nothing to do", extra={"status": meta["status"]})
        return
    ok = _try(draws.complete_items(meta, actor_user_id=None, reason="AUTO_COMPLETED",
                                   correlation_id=msg.get("correlationId")))
    logger.info("exchange completed automatically", extra={"applied": ok})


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


def _void_draw(meta: dict) -> bool:
    """Cancelled or dismissed: the current draw must never be used again (completed keeps 'finalized')."""
    if meta["status"] == sm.COMPLETED or not int(meta.get("currentDrawVersion") or 0):
        return False
    return _try([db.update(keys.ex_pk(meta["exchangeId"]), keys.draw_sk(int(meta["currentDrawVersion"])),
                           "SET #s = :void, voidedAt = :now", condition="#s IN (:p, :f)", names={"#s": "status"},
                           values={":void": "void", ":p": "provisional", ":f": "finalized",
                                   ":now": clock.now_iso()})])


def on_terminated(meta: dict, msg: dict) -> None:
    exchange_id = meta["exchangeId"]
    if not sm.is_terminal(meta["status"]):
        logger.warning("EXCHANGE_TERMINATED for a non-terminal exchange; ignored", extra={"status": meta["status"]})
        return
    deleted = schedules.delete_all(exchange_id)
    voided = _void_draw(meta)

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
                extra={"schedulesDeleted": deleted, "participantsReleased": released, "drawVoided": voided})


# ---------------------------------------------------------------- dispatch
HANDLERS = {
    "SCHEDULE_SYNC": on_schedule_sync,
    "REGISTRATION_DEADLINE": on_registration_deadline,
    "DRAW_AUTOSTART": on_draw_autostart,
    "DRAW_REQUESTED": on_draw_requested,
    "PARTICIPANT_WITHDREW": on_participant_withdrew,
    "PLANNING_DEADLINE": on_planning_deadline,
    "COMPLETE_DEADLINE": on_complete_deadline,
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


@metrics_.log_metrics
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
