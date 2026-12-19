"""Withdrawal transactions shared by fn-api-membership and account deletion (design §3.3, §3.1, §7.5).

Both callers get exactly the same writes, so a deleted account leaves an exchange the same way a
person pressing "withdraw" does (counters, audit, and in planning the redraw event).
"""

from botocore.exceptions import ClientError

from santa import audit, db, events, keys
from santa import state_machine as sm
from santa.errors import InvalidPhase, VersionConflict

PLANNING_STATUSES = (sm.PLANNING, sm.DRAW_READY, sm.RESOLUTION_PENDING)


def registration_withdrawal(exchange_id: str, uid: str, pid: str, prev: str, now_iso: str,
                            reason: str | None = None, actor: str | None = None) -> list[dict]:
    """joined/active -> withdrawn while registration is open."""
    pk = keys.ex_pk(exchange_id)
    part_set = "SET #status = :withdrawn, withdrawnAt = :now"
    part_values = {":withdrawn": "withdrawn", ":now": now_iso, ":prev": prev}
    if reason:
        part_set += ", withdrawalReason = :reason"
        part_values[":reason"] = reason
    meta_adds = "joinedCount :m1, withdrawnCount :one" + (", activeCount :m1" if prev == "active" else "")
    return [
        db.update(pk, keys.part_sk(pid), part_set, condition="#status = :prev", names={"#status": "status"},
                  values=part_values, on_fail=VersionConflict("Your participation changed. Reload and try again.")),
        db.update(pk, keys.META, f"ADD {meta_adds}",
                  condition="#status = :reg AND registrationDeadline > :now", names={"#status": "status"},
                  values={":one": 1, ":m1": -1, ":reg": sm.REGISTRATION, ":now": now_iso},
                  on_fail=InvalidPhase("Registration is closed.")),
        db.update(keys.user_pk(uid), keys.PROFILE, "ADD participatingActive :m1",
                  condition="participatingActive > :zero", values={":m1": -1, ":zero": 0},
                  on_fail=InvalidPhase()),
        db.put(audit.audit_item(exchange_id, "PARTICIPANT_WITHDREW", actor, {"participantId": pid})),
    ]


def planning_withdrawal(exchange_id: str, uid: str, pid: str, now_iso: str, reason: str | None = None,
                        actor: str | None = None, correlation_id: str | None = None) -> list[dict]:
    """Phase 2 withdrawal: mark the draw stale and let the engine redraw (PARTICIPANT_WITHDREW)."""
    pk = keys.ex_pk(exchange_id)
    part_set = "SET #status = :withdrawn, withdrawnAt = :now"
    part_values = {":withdrawn": "withdrawn", ":now": now_iso, ":active": "active"}
    if reason:
        part_set += ", withdrawalReason = :reason"
        part_values[":reason"] = reason
    statuses = {f":st{i}": s for i, s in enumerate(PLANNING_STATUSES)}
    return [
        db.update(pk, keys.part_sk(pid), part_set, condition="#status = :active", names={"#status": "status"},
                  values=part_values, on_fail=VersionConflict("Your participation changed. Reload and try again.")),
        db.update(pk, keys.META,
                  "SET drawStale = :t, updatedAt = :now "
                  "ADD activeCount :m1, joinedCount :m1, withdrawnCount :one, #version :one",
                  condition=f"#status IN ({', '.join(statuses)}) AND planningDeadline > :now",
                  names={"#status": "status", "#version": "version"},
                  values={":t": True, ":now": now_iso, ":m1": -1, ":one": 1, **statuses},
                  on_fail=InvalidPhase("Assignments are locked, so you can no longer withdraw.")),
        db.update(keys.user_pk(uid), keys.PROFILE, "ADD participatingActive :m1",
                  condition="participatingActive > :zero", values={":m1": -1, ":zero": 0},
                  on_fail=InvalidPhase()),
        db.put(audit.audit_item(exchange_id, "PARTICIPANT_WITHDREW", actor, {"participantId": pid,
                                                                            "phase": "planning"})),
        db.put(events.engine_event(exchange_id, "PARTICIPANT_WITHDREW", {"participantId": pid},
                                   correlation_id=correlation_id, dedup_id=f"{exchange_id}-withdrew-{pid}")),
    ]


def supersede_open_round(meta: dict, now_iso: str) -> None:
    """An open consent round no longer applies after a withdrawal (design §3.3 step 4).

    Best effort: if the engine closed the round meanwhile, there is nothing to do.
    """
    c, r = int(meta.get("activeCycle") or 0), int(meta.get("activeRound") or 0)
    if not (c and r):
        return
    try:
        db.table().update_item(Key={"PK": keys.ex_pk(meta["exchangeId"]), "SK": keys.round_sk(c, r)},
                               UpdateExpression="SET #s = :sup, closedAt = :now",
                               ConditionExpression="#s = :open", ExpressionAttributeNames={"#s": "status"},
                               ExpressionAttributeValues={":sup": "superseded", ":open": "awaiting_consent",
                                                          ":now": now_iso})
    except ClientError as exc:
        if not db.is_conditional_failure(exc):
            raise
