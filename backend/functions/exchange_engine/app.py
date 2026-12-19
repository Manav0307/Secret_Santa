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

import hashlib
import json
from datetime import timedelta

from aws_lambda_powertools import Tracer
from botocore.exceptions import ClientError

from santa import audit, aws, clock, config, db, draws, keys, membership, metrics, notify, resolution, schedules
from santa import state_machine as sm
from santa.errors import AlreadyExists, DrawInvalid, InvalidPhase, VersionConflict
from santa.log import get_logger

logger = get_logger()
tracer = Tracer()
metrics_ = metrics.get_metrics()

COUNTED = ("joined", "active")
PLANNING_STATUSES = (sm.PLANNING, sm.DRAW_READY, sm.RESOLUTION_PENDING)
MAX_COMMIT_ATTEMPTS = 3

DELETED_NAME = "Deleted user"
TOMBSTONE_DAYS = 2  # a deleted account's profile tombstone outlives any token still in use (1 h)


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


def _dismiss(meta: dict, reason: str, msg: dict, extra_set: dict | None = None) -> bool:
    ok = _try(sm.transition(meta, sm.DISMISSED, reason=reason, correlation_id=msg.get("correlationId"),
                            extra_set=extra_set))
    if ok:
        metrics.count("ExchangesDismissed")
    logger.info("exchange dismissed", extra={"reason": reason, "applied": ok})
    return ok


def _meta_update(meta: dict, sets: dict) -> dict:
    """A conditional META update (version must match) that keeps the GSI2 sweep keys in step."""
    sets = {**sets, "updatedAt": clock.now_iso()}
    if not sm.is_terminal(meta["status"]):
        sets.update(sm.sweep_keys({**meta, **sets}, meta["status"]))
    names = {"#v": "version", **{f"#a{i}": k for i, k in enumerate(sets)}}
    values = {":ver": int(meta["version"]), ":one": 1, **{f":a{i}": v for i, v in enumerate(sets.values())}}
    return db.update(keys.ex_pk(meta["exchangeId"]), keys.META,
                     "SET " + ", ".join(f"#a{i} = :a{i}" for i in range(len(sets))) + " ADD #v :one",
                     condition="#v = :ver", names=names, values=values, on_fail=VersionConflict())


def _user_ids(exchange_id: str, statuses=("active",)) -> list[str]:
    return [p["userId"] for p in _participants(exchange_id) if p.get("status") in statuses]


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
    ok = ("OPTIMAL", "INFEASIBLE", "UNKNOWN") if payload.get("mode") == "relax" else ("OPTIMAL", "INFEASIBLE")
    if resp.get("FunctionError") or body.get("status") not in ok:
        raise RuntimeError(f"solver failed: {resp.get('FunctionError') or body.get('error') or body.get('status')}")
    # counts and status only: never the restrictions or the result's edges
    logger.info("solver run", extra={"solverMode": payload.get("mode") or "assign",
                                     "solverStatus": body.get("status"), "solveMs": body.get("solveMs"),
                                     "participants": len(payload.get("participants", []))})
    return body


def _previous_mapping(exchange_id: str, draw: dict | None) -> dict[str, str]:
    if not draw:
        return {}
    v = int(draw["drawVersion"])
    found = db.batch_get([(keys.assign_pk(exchange_id, pid), keys.draw_sk(v)) for pid in draw["participantIds"]])
    return {item["PK"].rsplit("#", 1)[1]: item["recipientPid"] for item in found.values()}


def _notify_givers(meta: dict, parts_by_pid: dict, givers: list[str], redraw: bool, version: int) -> None:
    """Never names the recipient (design §5.3). Seeded per draw version: a retry doesn't notify twice."""
    notify.send([parts_by_pid[g]["userId"] for g in givers], "assignment_changed" if redraw else "draw_ready",
                meta, seed=f"{meta['exchangeId']}-draw-{version}", created_at=clock.now_iso())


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
        if meta["status"] == sm.RESOLUTION_PENDING and _round_is_open(meta):
            logger.info("a consent round is open: the draw waits for it")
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
            metrics.count("DrawsInfeasible")
            logger.info("no valid draw with the current restrictions: starting resolution",
                        extra={"participants": len(pids)})
            return start_resolution_round(meta, msg, time_limit=config.SOLVER_TIME_LIMIT_S, from_draw=True)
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
                                         "lastDrawOutcome": "OK", "lastDrawAttemptAt": now,
                                         "activeRound": 0, "activeRoundExpiresAt": None})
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
        if meta["status"] == sm.RESOLUTION_PENDING or int(meta.get("activeCycle") or 0):
            _end_cycle(meta, "superseded")  # a valid draw exists: the resolution cycle is over
        _notify_givers(meta, parts_by_pid, changed if cur else pids, redraw=bool(cur), version=nxt)
        metrics.count("Redraws" if cur else "DrawsCreated")
        logger.info("draw committed", extra={"drawVersion": nxt, "participants": len(pids),
                                             "changed": len(changed), "mode": mode})
        return "OK"
    raise RuntimeError("draw commit kept conflicting; the message will be retried")


# ---------------------------------------------------------------- resolution (§5.1, §6.2, §6.3)
def _round_is_open(meta: dict) -> bool:
    c, r = int(meta.get("activeCycle") or 0), int(meta.get("activeRound") or 0)
    if not (c and r):
        return False
    rnd = resolution.round_item(meta["exchangeId"], c, r)
    return bool(rnd) and rnd["status"] == resolution.OPEN


def _supersede_open_round(meta: dict) -> None:
    """Mark the cycle's last round and its pending proposals superseded (idempotent, outside transactions)."""
    exchange_id, pk = meta["exchangeId"], keys.ex_pk(meta["exchangeId"])
    c, r = int(meta.get("activeCycle") or 0), int(meta.get("lastRound") or meta.get("activeRound") or 0)
    if not (c and r):
        return
    _try([db.update(pk, keys.round_sk(c, r), "SET #s = :sup, closedAt = :now", condition="#s = :open",
                    names={"#s": "status"},
                    values={":sup": "superseded", ":open": resolution.OPEN, ":now": clock.now_iso()})])
    for prop in resolution.proposals(exchange_id, c, r):
        if prop["status"] == "pending":
            _try([db.update(pk, prop["SK"], "SET #s = :sup", condition="#s = :pending", names={"#s": "status"},
                            values={":sup": "superseded", ":pending": "pending"})])
    schedules.delete(exchange_id, schedules.round_expire_kind(c, r))
    schedules.delete(exchange_id, schedules.consent_reminder_kind(c, r))


def _end_cycle(meta: dict, status: str) -> None:
    """End the active cycle (superseded / dismissed) unless it already ended."""
    c = int(meta.get("activeCycle") or 0)
    if not c:
        return
    _supersede_open_round(meta)
    _try([db.update(keys.ex_pk(meta["exchangeId"]), keys.cycle_sk(c), "SET #s = :st, endedAt = :now",
                    condition="#s = :active", names={"#s": "status"},
                    values={":st": status, ":active": "active", ":now": clock.now_iso()})])


def _ensure_cycle(meta: dict, pids: list[str]) -> tuple[dict, int]:
    """start_new_cycle_if_needed: one cycle per active-participant set (design §0 item 8)."""
    exchange_id, h = meta["exchangeId"], draws.participant_set_hash(pids)
    c = int(meta.get("activeCycle") or 0)
    cycle = resolution.cycle_item(exchange_id, c)
    if cycle and cycle["status"] == "active" and cycle["participantSetHash"] == h:
        return meta, c
    if cycle and cycle["status"] == "active":
        _end_cycle(meta, "superseded")  # the participant set changed: locks and consents no longer apply
    new = c + 1
    now = clock.now_iso()
    items = [
        db.put({"PK": keys.ex_pk(exchange_id), "SK": keys.cycle_sk(new), "type": "CYCLE", "cycle": new,
                "participantSetHash": h, "participantCount": len(pids), "status": "active", "rejectedRounds": 0,
                "roundCount": 0, "startedAt": now}),
        _meta_update(meta, {"activeCycle": new, "activeRound": 0, "lastRound": 0, "activeRoundExpiresAt": None}),
    ]
    db.transact(items)
    logger.info("resolution cycle started", extra={"cycle": new, "participants": len(pids)})
    return _meta(exchange_id), new


def _organizer_notice(meta: dict, kind: str) -> None:
    notify.send([meta["organizerId"]], kind, meta)


def start_resolution_round(meta: dict, msg: dict, *, time_limit: int, retry: bool = False,
                           from_draw: bool = False) -> str:
    """Find the smallest relaxation and ask the affected owners (design §5.1 start_resolution_round)."""
    exchange_id = meta["exchangeId"]
    pk = keys.ex_pk(exchange_id)
    parts = draws.active_participants(exchange_id)
    pids = sorted(p["participantId"] for p in parts)
    if len(pids) < draws.MIN_PARTICIPANTS:
        _dismiss(meta, "NOT_ENOUGH_PARTICIPANTS", msg)
        return "DISMISSED"
    meta, c = _ensure_cycle(meta, pids)
    restrictions = resolution.active_restrictions(exchange_id, set(pids))
    locked, consented = resolution.locks(exchange_id, c), resolution.consents(exchange_id, c)
    result = solve({"mode": "relax", "participants": pids, "restrictions": restrictions, "locked": sorted(locked),
                    "timeLimitSeconds": time_limit})
    metrics.millis("SolverDurationMs", result.get("solveMs", 0))
    rnd = int(meta.get("lastRound") or 0) + 1
    now = clock.now_iso()

    if result["status"] == "INFEASIBLE":  # proven: even relaxing every unlocked restriction can't help
        _end_cycle(meta, "dismissed")
        _dismiss(_meta(exchange_id), "PROVEN_INFEASIBLE", msg, extra_set={"lastSolverResult": "INFEASIBLE"})
        return "DISMISSED"

    if result["status"] == "UNKNOWN":  # time limit hit: never treated as infeasible
        metrics.count("SolverUnknown")
        db.transact([
            db.put({"PK": pk, "SK": keys.round_sk(c, rnd), "type": "ROUND", "cycle": c, "round": rnd,
                    "status": "undetermined", "solverStatus": "UNKNOWN", "solverMs": result.get("solveMs", 0),
                    "retry": retry, "createdAt": now, "closedAt": now}),
            _meta_update(meta, {"lastRound": rnd, "lastSolverResult": "UNKNOWN"}),
            db.put(audit.audit_item(exchange_id, "RESOLUTION_UNDETERMINED", None, {"cycle": c, "round": rnd,
                                                                                   "retry": retry})),
        ])
        if not retry:
            at = clock.iso(clock.now() + timedelta(minutes=config.SOLVER_RETRY_DELAY_MINUTES))
            schedules.upsert(exchange_id, schedules.SOLVER_RETRY, at)
            logger.warning("solver timed out: retry scheduled", extra={"at": at})
        else:
            _organizer_notice(meta, "draw_undetermined")
            logger.warning("solver timed out twice: organizer told; the planning deadline still applies")
        return "UNKNOWN"

    solutions = result.get("solutions") or []
    if not solutions or solutions[0]["changes"] == 0:
        if from_draw:
            raise RuntimeError("solvers disagree: matching infeasible but no relaxation needed")
        return run_draw(meta, msg, mode="min_change")  # e.g. a withdrawal made the draw possible again

    candidates = resolution.tie_break(exchange_id, c, rnd, solutions)
    chosen = candidates[0]
    expires = resolution.round_expires_at(meta)
    if expires is None:
        db.transact([_meta_update(meta, {"lastSolverResult": "OPTIMAL"}),
                     db.put(audit.audit_item(exchange_id, "RESOLUTION_OUT_OF_TIME", None, {"cycle": c}))])
        _organizer_notice(meta, "resolution_out_of_time")
        logger.warning("not enough time for a consent round before the planning deadline")
        return "OUT_OF_TIME"

    by_rkey = {r["rkey"]: r for r in restrictions}
    props, pending_owners = [], set()
    for rk in chosen["rkeys"]:
        r = by_rkey[rk]
        auto = rk in consented
        prop = {"PK": pk, "SK": keys.prop_sk(c, rnd, rk), "type": "PROPOSAL", "cycle": c, "round": rnd,
                "ownerPid": r["owner"], "giverPid": r["giver"], "recipientPid": r["recipient"],
                "status": "accepted" if auto else "pending", "autoAccepted": auto, "proposedAt": now,
                "expiresAt": expires}
        if auto:
            prop["respondedAt"] = now
        else:
            pending_owners.add(r["owner"])
        props.append(db.put(prop))
    round_item = {"PK": pk, "SK": keys.round_sk(c, rnd), "type": "ROUND", "cycle": c, "round": rnd,
                  "status": resolution.OPEN, "solverStatus": "OPTIMAL", "solverMs": result.get("solveMs", 0),
                  "minimumChanges": chosen["changeCount"], "affectedParticipantCount": chosen["affectedCount"],
                  "optimalSolutionCount": len(candidates), "candidates": candidates, "proposalCount": len(props),
                  "expiresAt": expires, "createdAt": now}
    items = sm.transition(meta, sm.RESOLUTION_PENDING, reason="CONSENT_ROUND_STARTED",
                          correlation_id=msg.get("correlationId"),
                          extra_set={"activeCycle": c, "activeRound": rnd, "lastRound": rnd,
                                     "activeRoundExpiresAt": expires, "lastSolverResult": "OPTIMAL",
                                     "lastDrawOutcome": "NEEDS_CONSENT"})
    items += [db.put(round_item), *props,
              db.update(pk, keys.cycle_sk(c), "ADD roundCount :one", values={":one": 1}),
              db.put(audit.audit_item(exchange_id, "CONSENT_ROUND_STARTED", None,
                                      {"cycle": c, "round": rnd, "proposalCount": len(props)}))]
    db.transact(items)
    schedules.upsert(exchange_id, schedules.round_expire_kind(c, rnd), expires)
    owners_users = {p["participantId"]: p["userId"] for p in parts}
    if pending_owners:  # remind halfway through the consent window (design §5.4)
        start = clock.parse(now)
        schedules.upsert(exchange_id, schedules.consent_reminder_kind(c, rnd),
                         clock.iso(start + (clock.parse(expires) - start) / 2))
    notify.send([owners_users[o] for o in sorted(pending_owners)], "consent_requested", meta,
                seed=f"{exchange_id}-consent-{c}-{rnd}", created_at=now)
    metrics.count("ResolutionRounds")
    logger.info("consent round started", extra={"cycle": c, "round": rnd, "proposals": len(props),
                                                 "optimalSolutions": len(candidates)})
    if not pending_owners:  # every change was already agreed in this cycle
        evaluate_round(_meta(exchange_id), msg)
    return "ROUND_STARTED"


def evaluate_round(meta: dict, msg: dict) -> str:
    """Design §5.1 evaluate_round. A partial approval never changes any restriction (bundle rule)."""
    exchange_id, pk = meta["exchangeId"], keys.ex_pk(meta["exchangeId"])
    c, r = int(meta.get("activeCycle") or 0), int(meta.get("activeRound") or 0)
    if meta["status"] != sm.RESOLUTION_PENDING or not (c and r):
        return "SKIPPED"
    rnd = resolution.round_item(exchange_id, c, r)
    if not rnd or rnd["status"] != resolution.OPEN:
        return "SKIPPED"
    expired = (msg.get("type") == "ROUND_EXPIRED" and msg.get("kind") == schedules.round_expire_kind(c, r)
               and rnd["expiresAt"] <= clock.now_iso())
    props = resolution.proposals(exchange_id, c, r)
    pending = [p for p in props if p["status"] == "pending"]
    declined = [p for p in props if p["status"] == "rejected"]
    accepted = [p for p in props if p["status"] == "accepted"]
    now = clock.now_iso()

    def rk(p: dict) -> str:
        return keys.rkey(p["ownerPid"], p["giverPid"], p["recipientPid"])

    if declined or (expired and pending):
        outcome = "rejected" if declined else "expired"
        items = [db.update(pk, keys.round_sk(c, r), "SET #s = :out, closedAt = :now", condition="#s = :open",
                           names={"#s": "status"}, values={":out": outcome, ":open": resolution.OPEN, ":now": now}),
                 _meta_update(meta, {"activeRound": 0, "activeRoundExpiresAt": None}),
                 db.update(pk, keys.cycle_sk(c), "ADD rejectedRounds :one", values={":one": 1}),
                 db.put(audit.audit_item(exchange_id, "CONSENT_ROUND_CLOSED", None,
                                         {"cycle": c, "round": r, "outcome": outcome, "accepted": len(accepted),
                                          "declined": len(declined), "expired": len(pending) if expired else 0}))]
        for p in declined:
            items.append(db.put({"PK": pk, "SK": keys.lock_sk(c, rk(p)), "type": "LOCK", "roundNumber": r,
                                 "reason": "declined", "lockedAt": now}))
        if expired:
            for p in pending:  # no answer counts as a decline (design §0 item 9)
                items.append(db.update(pk, p["SK"], "SET #s = :exp", condition="#s = :pending",
                                       names={"#s": "status"}, values={":exp": "expired", ":pending": "pending"}))
                items.append(db.put({"PK": pk, "SK": keys.lock_sk(c, rk(p)), "type": "LOCK", "roundNumber": r,
                                     "reason": "expired", "lockedAt": now}))
        for p in accepted:  # retained consent: auto-accepted if proposed again in this cycle
            items.append(db.put({"PK": pk, "SK": keys.consent_sk(c, rk(p)), "type": "CONSENT",
                                 "proposalSk": p["SK"], "acceptedAt": p.get("respondedAt", now)}))
        if not _try(items):
            return "SKIPPED"
        schedules.delete(exchange_id, schedules.round_expire_kind(c, r))
        schedules.delete(exchange_id, schedules.consent_reminder_kind(c, r))
        logger.info("consent round closed", extra={"cycle": c, "round": r, "outcome": outcome})
        return start_resolution_round(_meta(exchange_id), msg, time_limit=config.SOLVER_TIME_LIMIT_S)

    if pending:
        return "WAITING"

    # everyone in the bundle agreed: relax exactly these restrictions, then draw at random
    items = [db.update(pk, keys.round_sk(c, r), "SET #s = :ok, closedAt = :now", condition="#s = :open",
                       names={"#s": "status"}, values={":ok": "approved", ":open": resolution.OPEN, ":now": now}),
             db.update(pk, keys.cycle_sk(c), "SET #s = :res, endedAt = :now", names={"#s": "status"},
                       values={":res": "resolved", ":now": now}),
             _meta_update(meta, {"activeRound": 0, "activeRoundExpiresAt": None}),
             db.put(audit.audit_item(exchange_id, "CONSENT_ROUND_APPROVED", None,
                                     {"cycle": c, "round": r, "relaxedCount": len(accepted)}))]
    for p in accepted:
        items.append(db.update(pk, keys.restr_sk(p["ownerPid"], p["giverPid"], p["recipientPid"]),
                               "SET #s = :relaxed, relaxedInRound = :r, relaxedAt = :now",
                               condition="#s = :active", names={"#s": "status"},
                               values={":relaxed": "relaxed", ":active": "active", ":r": f"{c}-{r}", ":now": now}))
    if not _try(items):
        return "SKIPPED"
    schedules.delete(exchange_id, schedules.round_expire_kind(c, r))
    schedules.delete(exchange_id, schedules.consent_reminder_kind(c, r))
    logger.info("consent round approved: drawing", extra={"cycle": c, "round": r, "relaxed": len(accepted)})
    return run_draw(_meta(exchange_id), msg, mode="initial")  # random among valid matchings of the relaxed graph


def on_round_message(meta: dict, msg: dict) -> None:
    evaluate_round(meta, msg)


def on_solver_retry(meta: dict, msg: dict) -> None:
    if meta["status"] not in PLANNING_STATUSES or _round_is_open(meta):
        return
    if meta["status"] == sm.DRAW_READY and not meta.get("drawStale"):
        return  # a valid draw appeared meanwhile
    start_resolution_round(meta, msg, time_limit=config.SOLVER_RETRY_TIME_LIMIT_S, retry=True)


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


# ---------------------------------------------------------------- NOTIFY_ALL (§5.3, Phase 6 §6.4)
def on_notify_all(meta: dict, msg: dict) -> None:
    """Fan out a many-recipient notification. Seeded by the event, so a redelivery adds nothing."""
    exchange_id, kind = meta["exchangeId"], (msg.get("payload") or {}).get("kind")
    if kind == "draw_finalized":
        recipients = _user_ids(exchange_id)                        # all active participants
    elif kind == "schedule_changed":                               # all members, not the organizer who changed it
        recipients = [u for u in _user_ids(exchange_id, COUNTED) if u != meta["organizerId"]]
    else:
        logger.error("NOTIFY_ALL with an unknown kind; dropped", extra={"kind": kind})
        return
    n = notify.send(recipients, kind, meta, seed=msg.get("dedupId") or f"{exchange_id}-{kind}",
                    created_at=msg.get("createdAt") or clock.now_iso())
    logger.info("notifications fanned out", extra={"kind": kind, "written": n})


# ---------------------------------------------------------------- REMINDER (§5.4)
def _registration_laggards(exchange_id: str) -> list[str]:
    """Members still joined (not confirmed), or confirmed with an empty wishlist."""
    wishes = {w["SK"].removeprefix("WISH#"): w for w in resolution.query_all(exchange_id, "WISH#")}
    out = []
    for p in _participants(exchange_id):
        wish = wishes.get(p["participantId"]) or {}
        empty = not (wish.get("note") or wish.get("items"))
        if p.get("status") == "joined" or (p.get("status") == "active" and empty):
            out.append(p["userId"])
    return out


def on_reminder(meta: dict, msg: dict) -> None:
    """Re-check the state when it fires: send nothing if the reminder no longer applies."""
    exchange_id, kind, now = meta["exchangeId"], msg.get("kind") or "", clock.now_iso()
    status, recipients, when, notif_kind = meta["status"], [], None, None
    if kind == schedules.REMIND_REGISTRATION:
        if status == sm.REGISTRATION and meta["registrationDeadline"] > now:
            recipients, when, notif_kind = (_registration_laggards(exchange_id), meta["registrationDeadline"],
                                            "registration_reminder")
    elif kind == schedules.REMIND_DRAW:
        auto = meta.get("drawAutoStartAt")
        if status in (sm.REGISTRATION, sm.PLANNING) and not meta.get("drawRequestedAt") and auto and auto > now:
            recipients, when, notif_kind = [meta["organizerId"]], auto, "draw_reminder"
    elif kind == schedules.REMIND_FINALIZE:
        if status in PLANNING_STATUSES and meta["planningDeadline"] > now:
            recipients, when, notif_kind = _user_ids(exchange_id), meta["planningDeadline"], "finalize_reminder"
    elif kind == schedules.REMIND_EXCHANGE:
        if status == sm.FINALIZED and meta["exchangeAt"] > now:
            recipients, when, notif_kind = _user_ids(exchange_id), meta["exchangeAt"], "exchange_reminder"
    elif kind.startswith("remind-consent-"):
        c, r = (int(x) for x in kind.removeprefix("remind-consent-").split("-"))
        rnd = resolution.round_item(exchange_id, c, r)
        if (status == sm.RESOLUTION_PENDING and int(meta.get("activeCycle") or 0) == c
                and int(meta.get("activeRound") or 0) == r and rnd and rnd["status"] == resolution.OPEN
                and rnd["expiresAt"] > now):
            owners = {p["ownerPid"] for p in resolution.proposals(exchange_id, c, r) if p["status"] == "pending"}
            users = {p["participantId"]: p["userId"] for p in _participants(exchange_id)}
            recipients, when, notif_kind = [users[o] for o in owners if o in users], rnd["expiresAt"], \
                "consent_reminder"
    else:
        logger.error("unknown reminder kind; dropped", extra={"kind": kind})
        return
    if not (notif_kind and recipients):
        logger.info("reminder no longer applies", extra={"kind": kind, "status": status})
        return
    n = notify.send(recipients, notif_kind, meta, when=when, seed=f"{exchange_id}-{kind}-{when}",
                    created_at=msg.get("deadline") or now)
    logger.info("reminder sent", extra={"kind": kind, "written": n})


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
    _end_cycle(meta, "dismissed" if meta["status"] == sm.DISMISSED else "superseded")  # open round too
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

    notified = 0
    if meta["status"] in (sm.DISMISSED, sm.CANCELLED):  # "Do not buy or send gifts" (§3.2)
        kind = "exchange_dismissed" if meta["status"] == sm.DISMISSED else "exchange_cancelled"
        recipients = [*_user_ids(exchange_id, COUNTED), meta["organizerId"]]
        notified = notify.send(recipients, kind, meta, seed=f"{exchange_id}-terminated",
                               created_at=meta.get("terminalAt") or clock.now_iso())

    if meta.get("GSI2PK") != keys.PURGE:  # normally already set by state_machine.transition
        purge_at = meta.get("purgeAt") or clock.iso(
            clock.parse(meta.get("terminalAt") or clock.now_iso()) + timedelta(days=config.PURGE_AFTER_DAYS))
        db.table().update_item(Key={"PK": keys.ex_pk(exchange_id), "SK": keys.META},
                               UpdateExpression="SET GSI2PK = :pk, GSI2SK = :sk",
                               ExpressionAttributeValues={":pk": keys.PURGE, ":sk": f"{purge_at}#{exchange_id}"})
    logger.info("exchange terminated: cleaned up",
                extra={"schedulesDeleted": deleted, "participantsReleased": released, "drawVoided": voided,
                       "notified": notified})


# ---------------------------------------------------------------- PURGE_EXCHANGE (§5.4, Phase 7)
def _all_items(pk: str, prefix: str = "") -> list[dict]:
    out, start = [], None
    while True:
        page, start = db.query_prefix(pk, prefix, consistent=True, start_key=start)
        out += page
        if not start:
            return out


def on_purge(meta: dict, msg: dict) -> None:
    """Delete everything an exchange left behind, 90 days after it ended. Safe to repeat."""
    exchange_id = meta["exchangeId"]
    if not sm.is_terminal(meta["status"]) or (meta.get("purgeAt") or "~") > clock.now_iso():
        logger.info("purge: not due; ignored", extra={"status": meta["status"]})
        return
    pk = keys.ex_pk(exchange_id)
    items = _all_items(pk)
    assignment_keys = []
    for part in (i for i in items if i["SK"].startswith("PART#")):
        apk = keys.assign_pk(exchange_id, part["participantId"])
        assignment_keys += [(apk, i["SK"]) for i in _all_items(apk)]
    db.batch_write(deletes=assignment_keys)
    if meta.get("inviteCode"):
        try:
            db.table().delete_item(Key={"PK": keys.invite_pk(meta["inviteCode"]), "SK": keys.INVITE},
                                   ConditionExpression="exchangeId = :x",
                                   ExpressionAttributeValues={":x": exchange_id})
        except ClientError as exc:
            if not db.is_conditional_failure(exc):
                raise
    db.batch_write(deletes=[(pk, i["SK"]) for i in items if i["SK"] != keys.META])
    db.table().delete_item(Key={"PK": pk, "SK": keys.META})  # last: a retry can still find the work
    logger.info("AUDIT_PURGED", extra={"terminalAt": meta.get("terminalAt"), "purgeAt": meta.get("purgeAt"),
                                       "itemsDeleted": len(items), "assignmentItemsDeleted": len(assignment_keys)})


# ---------------------------------------------------------------- ACCOUNT_DELETION (§3.1, Phase 7)
def _anon(user_id: str) -> str:
    return "sha256:" + hashlib.sha256(user_id.encode()).hexdigest()


def _gsi1_all(user_id: str, prefix: str) -> list[dict]:
    out, start = [], None
    while True:
        page, start = db.query_prefix(keys.user_pk(user_id), prefix, index="GSI1", start_key=start)
        out += page
        if not start:
            return out


def _ex_id(entry: dict) -> str:
    return entry["GSI1SK"].rsplit("#", 1)[-1]


def _delete_cognito_user(user_id: str) -> None:
    try:
        aws.client("cognito-idp").admin_delete_user(UserPoolId=config.USER_POOL_ID, Username=user_id)
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "UserNotFoundException":
            raise


def _blockers(parts: list[dict], organized: list[dict], metas: dict) -> list[str]:
    def meta_of(entry):
        return metas.get((keys.ex_pk(_ex_id(entry)), keys.META))
    out = [f"organizes {_ex_id(o)}" for o in organized if (m := meta_of(o)) and not sm.is_terminal(m["status"])]
    out += [f"finalized {_ex_id(p)}" for p in parts
            if (m := meta_of(p)) and m["status"] == sm.FINALIZED and p.get("status") == "active"]
    return out


def on_account_deletion(msg: dict) -> None:
    """Withdraw from running exchanges, erase personal data, anonymize history, delete the login.

    Every step is idempotent: a retry (or a duplicate message) finishes the job.
    """
    uid = msg.get("userId")
    if not uid:
        logger.error("ACCOUNT_DELETION without userId; dropped")
        return
    upk = keys.user_pk(uid)
    profile = db.get(upk, keys.PROFILE, consistent=True)
    if profile and profile.get("deletedAt"):
        _delete_cognito_user(uid)  # data already gone; make sure the login is too
        return
    if not profile or not profile.get("deletionRequestedAt"):
        logger.warning("account deletion was not requested; ignored")
        return

    parts, organized = _gsi1_all(uid, "PART#"), _gsi1_all(uid, "ORG#")
    ex_ids = sorted({_ex_id(e) for e in parts + organized})
    metas = db.batch_get([(keys.ex_pk(x), keys.META) for x in ex_ids]) if ex_ids else {}
    if blockers := _blockers(parts, organized, metas):  # something changed since the request
        db.table().update_item(Key={"PK": upk, "SK": keys.PROFILE}, UpdateExpression="REMOVE deletionRequestedAt")
        logger.warning("account deletion blocked; request cleared", extra={"blockers": len(blockers)})
        return

    # 1. leave running exchanges through the normal withdrawal flow (planning -> redraw)
    now, waiting = clock.now_iso(), 0
    for part in parts:
        meta = metas.get((keys.ex_pk(_ex_id(part)), keys.META))
        if not meta or sm.is_terminal(meta["status"]) or part.get("status") not in COUNTED:
            continue
        x, pid = meta["exchangeId"], part["participantId"]
        if meta["status"] == sm.REGISTRATION and meta["registrationDeadline"] > now:
            ok = _try(membership.registration_withdrawal(x, uid, pid, part["status"], now))
        elif meta["status"] in PLANNING_STATUSES and meta["planningDeadline"] > now and part["status"] == "active":
            ok = _try(membership.planning_withdrawal(x, uid, pid, now, correlation_id=msg.get("correlationId")))
            if ok:
                membership.supersede_open_round(meta, now)
        else:
            ok = False  # between phases (a deadline is being processed): try again shortly
        waiting += not ok
    if waiting:
        raise RuntimeError("an exchange is changing phase; account deletion will be retried")

    # 2. personal data in exchanges, and anonymized history
    for x in ex_ids:
        pk = keys.ex_pk(x)
        member = db.get(pk, keys.member_sk(uid), consistent=True)
        pid = (member or {}).get("participantId") or next(
            (p["participantId"] for p in parts if _ex_id(p) == x), None)
        if pid:
            db.table().delete_item(Key={"PK": pk, "SK": keys.wish_sk(pid)})
            apk = keys.assign_pk(x, pid)
            db.batch_write(deletes=[(apk, i["SK"]) for i in _all_items(apk, "PLAN#")])  # my gift ideas
            ended = sm.is_terminal((metas.get((pk, keys.META)) or {"status": sm.CANCELLED})["status"])
            anon = {"Key": {"PK": pk, "SK": keys.part_sk(pid)},
                    "UpdateExpression": "SET displayName = :n, userId = :anon REMOVE GSI1PK, GSI1SK",
                    "ConditionExpression": "attribute_exists(PK)",
                    "ExpressionAttributeValues": {":n": DELETED_NAME, ":anon": _anon(uid)}}
            if not ended:  # in a running exchange only once I'm no longer counted
                anon["ConditionExpression"] += " AND NOT #s IN (:j, :a)"
                anon["ExpressionAttributeNames"] = {"#s": "status"}
                anon["ExpressionAttributeValues"].update({":j": "joined", ":a": "active"})
            try:  # history keeps the row, not the person
                db.table().update_item(**anon)
            except ClientError as exc:
                if not db.is_conditional_failure(exc):
                    raise
        if member:
            db.table().delete_item(Key={"PK": pk, "SK": keys.member_sk(uid)})
        for item in _all_items(pk, "AUDIT#"):
            if item.get("actorUserId") == uid:
                db.table().update_item(Key={"PK": pk, "SK": item["SK"]}, UpdateExpression="SET actorUserId = :a",
                                       ExpressionAttributeValues={":a": _anon(uid)})
        for item in _all_items(pk, "INC#"):
            if item.get("reporterUserId") == uid:
                db.table().update_item(Key={"PK": pk, "SK": item["SK"]},
                                       UpdateExpression="SET reporterUserId = :a, reporterName = :n",
                                       ExpressionAttributeValues={":a": _anon(uid), ":n": DELETED_NAME})
        meta = metas.get((pk, keys.META))
        if meta and meta.get("organizerId") == uid and sm.is_terminal(meta["status"]):
            db.table().update_item(Key={"PK": pk, "SK": keys.META},
                                   UpdateExpression="SET organizerId = :a, organizerName = :n REMOVE GSI1PK, GSI1SK",
                                   ExpressionAttributeValues={":a": _anon(uid), ":n": DELETED_NAME})

    # 3. my own partition: notifications, idempotency keys, events; the profile becomes a tombstone
    own = [i for i in _all_items(upk) if i["SK"] != keys.PROFILE]
    db.batch_write(deletes=[(upk, i["SK"]) for i in own])
    db.table().put_item(Item={"PK": upk, "SK": keys.PROFILE, "type": "USER_DELETED", "deletedAt": now,
                              "ttl": clock.ttl_in(days=TOMBSTONE_DAYS)})

    # 4. the login itself
    _delete_cognito_user(uid)
    metrics.count("AccountsDeleted")
    logger.info("account deleted", extra={"exchanges": len(ex_ids), "ownItemsDeleted": len(own)})


# ---------------------------------------------------------------- dispatch
HANDLERS = {
    "SCHEDULE_SYNC": on_schedule_sync,
    "REGISTRATION_DEADLINE": on_registration_deadline,
    "DRAW_AUTOSTART": on_draw_autostart,
    "DRAW_REQUESTED": on_draw_requested,
    "PARTICIPANT_WITHDREW": on_participant_withdrew,
    "PLANNING_DEADLINE": on_planning_deadline,
    "COMPLETE_DEADLINE": on_complete_deadline,
    "ROUND_RESPONSE": on_round_message,
    "ROUND_EXPIRED": on_round_message,
    "SOLVER_RETRY": on_solver_retry,
    "NOTIFY_ALL": on_notify_all,
    "REMINDER": on_reminder,
    "PURGE_EXCHANGE": on_purge,
}


def handle(msg: dict) -> None:
    msg_type = msg.get("type")
    exchange_id = msg.get("exchangeId")
    logger.append_keys(correlationId=msg.get("correlationId"), exchangeId=exchange_id, messageType=msg_type)

    if msg_type == "ACCOUNT_DELETION":  # user-scoped (FIFO group = userId)
        on_account_deletion(msg)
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
    if sm.is_terminal(meta["status"]) and msg_type not in ("SCHEDULE_SYNC", "PURGE_EXCHANGE"):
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
