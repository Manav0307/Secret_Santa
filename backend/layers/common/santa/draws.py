"""Draw rules shared by the engine and fn-api-draw (design §3.6, §5.1, §7.5).

Nothing here reads `ASSIGN#` items, so fn-api-draw can finalize behind the IAM fence. Finalize
revalidation works on the draw's fingerprints instead: when the engine stages a draw it has
already checked every assignment against exactly these participants and restrictions
(and the solver re-checks too), and it stores `participantSetHash` and `constraintsHash` on
the DRAW item. If both still match the current state, the draw is still valid.
"""

import hashlib
from datetime import timedelta

from santa import audit, clock, db, events, keys
from santa import state_machine as sm
from santa.errors import DrawInvalid, InvalidPhase, VersionConflict

MIN_PARTICIPANTS = 3
STAGING_MAX_AGE = timedelta(hours=1)


# ---------------------------------------------------------------- fingerprints
def _sha(parts: list[str]) -> str:
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def participant_set_hash(pids) -> str:
    return _sha(sorted(pids))


def constraints_hash(edges) -> str:
    return _sha(sorted(f"{g}>{r}" for g, r in edges))


# ---------------------------------------------------------------- current state
def _all(exchange_id: str, prefix: str) -> list[dict]:
    out, start = [], None
    while True:
        page, start = db.query_prefix(keys.ex_pk(exchange_id), prefix, consistent=True, start_key=start)
        out += page
        if not start:
            return out


def active_participants(exchange_id: str) -> list[dict]:
    return [p for p in _all(exchange_id, "PART#") if p.get("status") == "active"]


def forbidden_edges(exchange_id: str, active_pids: set[str]) -> list[tuple[str, str]]:
    """Directed edges forbidden by active restrictions among active participants (design §7.3 #10)."""
    edges = set()
    for r in _all(exchange_id, "RESTR#"):
        if r.get("status") != "active":
            continue
        if {r["ownerPid"], r["giverPid"], r["recipientPid"]} <= active_pids:
            edges.add((r["giverPid"], r["recipientPid"]))
    return sorted(edges)


def current_draw(meta: dict) -> dict | None:
    v = int(meta.get("currentDrawVersion") or 0)
    return db.get(keys.ex_pk(meta["exchangeId"]), keys.draw_sk(v)) if v else None


def fingerprints_match(meta: dict, draw: dict | None) -> tuple[bool, list[str]]:
    """Is the current draw still valid for today's participants and restrictions?"""
    if not draw:
        return False, []
    pids = [p["participantId"] for p in active_participants(meta["exchangeId"])]
    ok = (draw.get("participantSetHash") == participant_set_hash(pids)
          and draw.get("constraintsHash") == constraints_hash(forbidden_edges(meta["exchangeId"], set(pids))))
    return ok, pids


# ---------------------------------------------------------------- finalize (§3.6, §7.5)
def finalize_items(meta: dict, *, actor_user_id: str | None, reason: str, correlation_id: str | None) -> list[dict]:
    """Transaction items for DRAW_READY -> FINALIZED. Raises if the draw can't be finalized."""
    if meta["status"] != sm.DRAW_READY:
        raise InvalidPhase("The draw can only be locked when it's ready.")
    if meta.get("drawStale") or meta.get("activeRound"):
        raise DrawInvalid("The draw is being recalculated. Try again in a moment.")
    draw = current_draw(meta)
    if not draw or draw.get("status") != "provisional":
        raise DrawInvalid()
    ok, pids = fingerprints_match(meta, draw)
    if not ok:
        raise DrawInvalid()

    exchange_id, now = meta["exchangeId"], clock.now_iso()
    pk = keys.ex_pk(exchange_id)
    items = sm.transition(meta, sm.FINALIZED, actor_user_id=actor_user_id, reason=reason,
                          extra_set={"finalizedAt": now}, correlation_id=correlation_id)
    items += [
        db.update(pk, draw["SK"], "SET #s = :fin, finalizedAt = :now",
                  condition="#s = :prov AND participantSetHash = :h",
                  names={"#s": "status"},
                  values={":fin": "finalized", ":prov": "provisional", ":now": now,
                          ":h": participant_set_hash(pids)},
                  on_fail=DrawInvalid()),
        db.put(events.engine_event(exchange_id, "NOTIFY_ALL", {"kind": "draw_finalized"},
                                   correlation_id=correlation_id, dedup_id=f"{exchange_id}-finalized")),
    ]
    return items


def complete_items(meta: dict, *, actor_user_id: str | None, reason: str, correlation_id: str | None) -> list[dict]:
    if meta["status"] != sm.FINALIZED:
        raise InvalidPhase("Only a locked exchange can be completed.")
    return sm.transition(meta, sm.COMPLETED, actor_user_id=actor_user_id, reason=reason,
                         correlation_id=correlation_id)


def request_draw_items(meta: dict, *, requested_by: str, actor_user_id: str | None,
                       correlation_id: str | None) -> list[dict]:
    """Mark the draw requested (once) and enqueue DRAW_REQUESTED, atomically."""
    exchange_id, now = meta["exchangeId"], clock.now_iso()
    sets = {"drawRequestedAt": now, "drawRequestedBy": requested_by, "updatedAt": now}
    sets.update(sm.sweep_keys({**meta, **sets}, sm.PLANNING))
    names = {f"#a{i}": k for i, k in enumerate(sets)}
    values = {f":a{i}": v for i, v in enumerate(sets.values())}

    def on_fail(old):
        if old and old.get("drawRequestedAt"):
            return InvalidPhase("The draw has already been started.")
        if old and old.get("status") != sm.PLANNING:
            return InvalidPhase()
        return VersionConflict()

    return [
        db.update(keys.ex_pk(exchange_id), keys.META,
                  "SET " + ", ".join(f"#a{i} = :a{i}" for i in range(len(sets))) + " ADD #v :one",
                  condition="#st = :planning AND #v = :ver AND attribute_not_exists(drawRequestedAt)",
                  names={**names, "#st": "status", "#v": "version"},
                  values={**values, ":planning": sm.PLANNING, ":ver": int(meta["version"]), ":one": 1},
                  on_fail=on_fail),
        db.put(audit.audit_item(exchange_id, "DRAW_REQUESTED", actor_user_id, {"mode": requested_by})),
        db.put(events.engine_event(exchange_id, "DRAW_REQUESTED", {"requestedBy": requested_by},
                                   correlation_id=correlation_id, dedup_id=f"{exchange_id}-draw-requested")),
    ]


def staging_is_abandoned(draw: dict) -> bool:
    return (draw.get("status") == "staging"
            and clock.parse(draw["createdAt"]) < clock.now() - STAGING_MAX_AGE)
