"""Exchange state machine: the single source of truth for status changes (design §4).

`transition()` is the only code that writes an exchange's `status`. It returns transaction
items: a conditional META update (status and version must still match what was read), an
AUDIT# item, and, for terminal states, an EXCHANGE_TERMINATED event.
"""

from datetime import timedelta

from santa import audit, clock, config, db, events, keys
from santa.errors import InvalidPhase, VersionConflict

REGISTRATION = "REGISTRATION"
PLANNING = "PLANNING"
DRAW_READY = "DRAW_READY"
RESOLUTION_PENDING = "RESOLUTION_PENDING"
FINALIZED = "FINALIZED"
DISMISSED = "DISMISSED"
COMPLETED = "COMPLETED"
CANCELLED = "CANCELLED"

ALL_STATUSES = (REGISTRATION, PLANNING, DRAW_READY, RESOLUTION_PENDING, FINALIZED,
                DISMISSED, COMPLETED, CANCELLED)
TERMINAL = frozenset({DISMISSED, COMPLETED, CANCELLED})
NON_TERMINAL = tuple(s for s in ALL_STATUSES if s not in TERMINAL)

# from -> allowed targets (design §4 table)
TRANSITIONS: dict[str, frozenset[str]] = {
    REGISTRATION: frozenset({PLANNING, DISMISSED, CANCELLED}),
    PLANNING: frozenset({DRAW_READY, RESOLUTION_PENDING, DISMISSED, CANCELLED}),
    DRAW_READY: frozenset({DRAW_READY, RESOLUTION_PENDING, DISMISSED, FINALIZED, CANCELLED}),
    RESOLUTION_PENDING: frozenset({DRAW_READY, RESOLUTION_PENDING, DISMISSED, CANCELLED}),
    FINALIZED: frozenset({COMPLETED, CANCELLED}),
    DISMISSED: frozenset(),
    COMPLETED: frozenset(),
    CANCELLED: frozenset(),
}


def can_transition(from_status: str, to_status: str) -> bool:
    return to_status in TRANSITIONS.get(from_status, frozenset())


def is_terminal(status: str) -> bool:
    return status in TERMINAL


def complete_at(exchange: dict) -> str:
    """When a FINALIZED exchange completes automatically (exchangeAt + completion delay)."""
    return clock.iso(clock.parse(exchange["exchangeAt"]) + timedelta(hours=config.COMPLETION_DELAY_HOURS))


def next_deadline(exchange: dict, status: str) -> str | None:
    """The next time the scheduler must look at an exchange in `status` (GSI2 sweep key)."""
    if status == REGISTRATION:
        return exchange["registrationDeadline"]
    if status == PLANNING:
        auto = exchange.get("drawAutoStartAt")
        if auto and not exchange.get("drawRequestedAt"):
            return min(auto, exchange["planningDeadline"])
        return exchange["planningDeadline"]
    if status == RESOLUTION_PENDING:
        expires = exchange.get("activeRoundExpiresAt") if exchange.get("activeRound") else None
        return min(expires, exchange["planningDeadline"]) if expires else exchange["planningDeadline"]
    if status == DRAW_READY:
        return exchange["planningDeadline"]
    if status == FINALIZED:
        return complete_at(exchange)
    return None


def sweep_keys(exchange: dict, status: str) -> dict:
    """GSI2 keys for a non-terminal status (design §7.2)."""
    deadline = next_deadline(exchange, status)
    return keys.gsi2_sched(status, deadline, exchange["exchangeId"]) if deadline else {}


def _meta_on_fail(from_status: str, expected_version: int):
    def on_fail(old: dict | None):
        if old is None or old.get("status") != from_status:
            return InvalidPhase()
        return VersionConflict()
    return on_fail


def transition(
    exchange: dict,
    to_status: str,
    *,
    actor_user_id: str | None = None,
    reason: str | None = None,
    extra_set: dict | None = None,
    correlation_id: str | None = None,
) -> list[dict]:
    """Return the transaction items for moving `exchange` (the META item as read) to `to_status`.

    `extra_set` adds more attributes to SET in the same update (e.g. currentDrawVersion).
    """
    from_status = exchange["status"]
    if not can_transition(from_status, to_status):
        raise InvalidPhase(f"Can't move from {from_status} to {to_status}.")

    exchange_id = exchange["exchangeId"]
    version = int(exchange["version"])
    now = clock.now_iso()

    sets = {"status": to_status, "updatedAt": now, **(extra_set or {})}
    if to_status in TERMINAL:
        purge_at = clock.iso(clock.now() + timedelta(days=config.PURGE_AFTER_DAYS))
        sets.update({"terminalAt": now, "purgeAt": purge_at, "terminalReason": reason or to_status},
                    **keys.gsi2_purge(purge_at, exchange_id))
    else:
        future = {**exchange, **sets}
        gsi2 = sweep_keys(future, to_status)
        sets.update(gsi2)

    names = {"#status": "status", "#version": "version"}
    values = {":from": from_status, ":v": version, ":one": 1}
    set_parts = []
    for i, (attr, value) in enumerate(sets.items()):
        names[f"#a{i}"] = attr
        values[f":a{i}"] = value
        set_parts.append(f"#a{i} = :a{i}")
    expr = "SET " + ", ".join(set_parts) + " ADD #version :one"
    removals = []
    if to_status not in TERMINAL and "GSI2PK" not in sets:
        removals = ["GSI2PK", "GSI2SK"]
    if removals:
        for j, attr in enumerate(removals):
            names[f"#r{j}"] = attr
        expr += " REMOVE " + ", ".join(f"#r{j}" for j in range(len(removals)))

    items = [
        db.update(
            keys.ex_pk(exchange_id), keys.META, expr,
            condition="#status = :from AND #version = :v",
            names=names, values=values,
            on_fail=_meta_on_fail(from_status, version),
        ),
        db.put(audit.audit_item(exchange_id, "STATUS_CHANGED", actor_user_id,
                                {"from": from_status, "to": to_status, "reason": reason})),
    ]
    if to_status in TERMINAL:
        items.append(db.put(events.engine_event(
            exchange_id, "EXCHANGE_TERMINATED",
            {"status": to_status, "reason": reason or to_status},
            correlation_id=correlation_id,
            dedup_id=f"{exchange_id}-terminated",
        )))
    return items
