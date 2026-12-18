"""fn-api-membership: invite preview, join / rejoin, confirm, withdraw (design §3.3, §7.5).

Withdrawal works in registration and, from Phase 4, during planning (it marks the draw stale
and the engine runs a minimum-change redraw). Once the draw is locked (FINALIZED) it's closed.
"""

import re

from aws_lambda_powertools import Tracer
from aws_lambda_powertools.logging import correlation_paths
from pydantic import Field

from santa import api, audit, auth, clock, config, db, events, ids, keys, profiles, views
from santa import state_machine as sm
from santa.errors import (
    AlreadyMember,
    ExchangeFull,
    InvalidPhase,
    InviteExpired,
    NotFound,
    RemovedByOrganizer,
    UserLimitReached,
    VersionConflict,
)
from santa.log import get_logger
from santa.models import StrictModel

logger = get_logger()
tracer = Tracer()
app = api.create_app()

_CODE_RE = re.compile(r"^[0-9A-Za-z]{22}$")


class WithdrawBody(StrictModel):
    reason: str | None = Field(default=None, max_length=500)


def _uid() -> str:
    uid = auth.user_id(app.current_event)
    logger.append_keys(userId=uid)
    return uid


def _resolve_invite(code: str) -> dict:
    """INVITE#code -> exchange META. Unknown codes are 404; closed registration is 410."""
    if not _CODE_RE.match(code):
        raise NotFound("Invite not found.")
    guard = db.get(keys.invite_pk(code), keys.INVITE)
    if not guard:
        raise NotFound("Invite not found.")
    meta = db.get(keys.ex_pk(guard["exchangeId"]), keys.META)
    if not meta or meta.get("inviteCode") != code:
        raise NotFound("Invite not found.")
    if not views.registration_open(meta):
        raise InviteExpired()
    return meta


def _my_participant(exchange_id: str, uid: str) -> dict | None:
    pk = keys.ex_pk(exchange_id)
    member = db.get(pk, keys.member_sk(uid))
    if not member:
        return None
    return db.get(pk, keys.part_sk(member["participantId"]))


def _join_meta_fail(code: str):
    def on_fail(old):
        if old is None or old.get("status") != sm.REGISTRATION or old.get("inviteCode") != code \
                or old.get("registrationDeadline", "") <= clock.now_iso():
            return InviteExpired()
        return ExchangeFull()
    return on_fail


def _limit_fail(_old):
    return UserLimitReached(f"You can take part in at most {config.MAX_PARTICIPATING_ACTIVE} active exchanges.")


# ---------------------------------------------------------------- GET /invites/{code}
@app.get("/invites/<code>")
def preview_invite(code: str):
    uid = _uid()
    meta = _resolve_invite(code)
    part = _my_participant(meta["exchangeId"], uid)
    profile = db.get(keys.user_pk(uid), keys.PROFILE)
    full = int(meta.get("joinedCount", 0)) >= int(meta["maxParticipants"])
    at_limit = bool(profile) and int(profile.get("participatingActive", 0)) >= config.MAX_PARTICIPATING_ACTIVE
    part_status = part["status"] if part else None
    if part_status in views.COUNTED:
        reason = "ALREADY_MEMBER"
    elif part_status == "removed":
        reason = "REMOVED_BY_ORGANIZER"
    elif full:
        reason = "EXCHANGE_FULL"
    elif at_limit:
        reason = "USER_LIMIT_REACHED"
    else:
        reason = None
    return {
        "exchangeId": meta["exchangeId"],
        "name": meta["name"],
        "description": meta.get("description"),
        "organizerName": meta.get("organizerName"),
        "budget": views.budget(meta),
        "deadlines": views.deadlines(meta),
        "participantCount": int(meta.get("joinedCount", 0)),
        "maxParticipants": int(meta["maxParticipants"]),
        "canJoin": reason is None,
        "cannotJoinReason": reason,
        "participationStatus": part_status,
    }


# ---------------------------------------------------------------- POST /invites/{code}/join
@app.post("/invites/<code>/join")
def join(code: str):
    uid = _uid()
    meta = _resolve_invite(code)
    exchange_id = meta["exchangeId"]
    pk = keys.ex_pk(exchange_id)
    profile = profiles.ensure_profile(uid, auth.claims(app.current_event))
    now_iso = clock.now_iso()
    member = db.get(pk, keys.member_sk(uid))

    meta_update = dict(
        condition=("#status = :reg AND joinedCount < maxParticipants AND registrationDeadline > :now "
                   "AND inviteCode = :code"),
        names={"#status": "status"},
        on_fail=_join_meta_fail(code),
    )
    profile_update = db.update(keys.user_pk(uid), keys.PROFILE, "ADD participatingActive :one",
                               condition="attribute_exists(PK) AND participatingActive < :max",
                               values={":one": 1, ":max": config.MAX_PARTICIPATING_ACTIVE}, on_fail=_limit_fail)

    if member is None:  # ---- new join
        pid = ids.new_id()
        items = [
            db.put({"PK": pk, "SK": keys.member_sk(uid), "type": "MEMBER", "userId": uid,
                    "participantId": pid, "joinedAt": now_iso},
                   condition="attribute_not_exists(PK)", on_fail=AlreadyMember()),
            db.put({"PK": pk, "SK": keys.part_sk(pid), "type": "PARTICIPANT", "participantId": pid,
                    "userId": uid, "displayName": profile["displayName"], "status": "joined",
                    "restrictionCount": 0, "joinedAt": now_iso,
                    **keys.gsi1_participant(uid, now_iso, exchange_id)},
                   condition="attribute_not_exists(PK)"),
            db.update(pk, keys.META, "ADD joinedCount :one",
                      values={":one": 1, ":reg": sm.REGISTRATION, ":now": now_iso, ":code": code}, **meta_update),
            profile_update,
            db.put(audit.audit_item(exchange_id, "PARTICIPANT_JOINED", uid, {"participantId": pid})),
        ]
        db.transact(items)
        logger.info("participant joined", extra={"exchangeId": exchange_id})
        return api.json_response({"exchangeId": exchange_id, "participantId": pid, "status": "joined"}, 201)

    pid = member["participantId"]
    part = db.get(pk, keys.part_sk(pid))
    status = part["status"] if part else None
    if status == "removed":
        raise RemovedByOrganizer()
    if status in views.COUNTED:
        raise AlreadyMember()
    if status != "withdrawn":
        raise InvalidPhase()

    # ---- rejoin after my own withdrawal (§7.5)
    items = [
        db.condition_check(pk, keys.member_sk(uid), "attribute_exists(PK)"),
        db.update(pk, keys.part_sk(pid),
                  "SET #status = :joined, joinedAt = :now, displayName = :name "
                  "REMOVE withdrawnAt, withdrawalReason, confirmedAt",
                  condition="#status = :withdrawn", names={"#status": "status"},
                  values={":joined": "joined", ":withdrawn": "withdrawn", ":now": now_iso,
                          ":name": profile["displayName"]},
                  on_fail=AlreadyMember()),
        db.update(pk, keys.META, "ADD joinedCount :one, withdrawnCount :m1",
                  values={":one": 1, ":m1": -1, ":reg": sm.REGISTRATION, ":now": now_iso, ":code": code},
                  **meta_update),
        profile_update,
        db.put(audit.audit_item(exchange_id, "PARTICIPANT_REJOINED", uid, {"participantId": pid})),
    ]
    db.transact(items)
    logger.info("participant rejoined", extra={"exchangeId": exchange_id})
    return api.json_response({"exchangeId": exchange_id, "participantId": pid, "status": "joined",
                              "rejoined": True}, 200)


# ---------------------------------------------------------------- POST /exchanges/{id}/confirm
@app.post("/exchanges/<exchange_id>/confirm")
def confirm(exchange_id: str):
    uid = _uid()
    access = auth.load_exchange(exchange_id, uid)
    pid = auth.require_member(access)
    pk = keys.ex_pk(exchange_id)
    part = db.get(pk, keys.part_sk(pid))
    if part["status"] == "active":
        return {"exchangeId": exchange_id, "participantId": pid, "status": "active"}
    if part["status"] != "joined":
        raise InvalidPhase("Only people who joined can confirm.")
    if not views.registration_open(access.exchange):
        raise InvalidPhase("Registration is closed.")
    now_iso = clock.now_iso()
    db.transact([
        db.update(pk, keys.part_sk(pid), "SET #status = :active, confirmedAt = :now",
                  condition="#status = :joined", names={"#status": "status"},
                  values={":active": "active", ":joined": "joined", ":now": now_iso},
                  on_fail=VersionConflict("Your participation changed. Reload and try again.")),
        db.update(pk, keys.META, "ADD activeCount :one",
                  condition="#status = :reg AND registrationDeadline > :now", names={"#status": "status"},
                  values={":one": 1, ":reg": sm.REGISTRATION, ":now": now_iso},
                  on_fail=InvalidPhase("Registration is closed.")),
        db.put(audit.audit_item(exchange_id, "PARTICIPANT_CONFIRMED", uid, {"participantId": pid})),
    ])
    logger.info("participant confirmed", extra={"exchangeId": exchange_id})
    return {"exchangeId": exchange_id, "participantId": pid, "status": "active"}


# ---------------------------------------------------------------- POST /exchanges/{id}/withdraw
@app.post("/exchanges/<exchange_id>/withdraw")
def withdraw(exchange_id: str):
    uid = _uid()
    access = auth.load_exchange(exchange_id, uid)
    pid = auth.require_member(access)
    body = api.parse_body(app, WithdrawBody)
    meta = access.exchange
    if meta["status"] in PLANNING_STATUSES:
        return _withdraw_during_planning(exchange_id, uid, pid, meta, body)
    if meta["status"] != sm.REGISTRATION:
        raise InvalidPhase("Assignments are locked, so you can no longer withdraw. Contact the organizer.")
    if not views.registration_open(meta):
        raise InvalidPhase("Registration is closed.")
    pk = keys.ex_pk(exchange_id)
    part = db.get(pk, keys.part_sk(pid))
    prev = part["status"]
    if prev == "withdrawn":
        return {"exchangeId": exchange_id, "participantId": pid, "status": "withdrawn"}
    if prev not in views.COUNTED:
        raise InvalidPhase("You're not an active participant.")

    now_iso = clock.now_iso()
    part_set = "SET #status = :withdrawn, withdrawnAt = :now"
    part_values = {":withdrawn": "withdrawn", ":now": now_iso, ":prev": prev}
    if body.reason:
        part_set += ", withdrawalReason = :reason"
        part_values[":reason"] = body.reason
    meta_adds = "joinedCount :m1, withdrawnCount :one" + (", activeCount :m1" if prev == "active" else "")
    db.transact([
        db.update(pk, keys.part_sk(pid), part_set, condition="#status = :prev", names={"#status": "status"},
                  values=part_values, on_fail=VersionConflict("Your participation changed. Reload and try again.")),
        db.update(pk, keys.META, f"ADD {meta_adds}",
                  condition="#status = :reg AND registrationDeadline > :now", names={"#status": "status"},
                  values={":one": 1, ":m1": -1, ":reg": sm.REGISTRATION, ":now": now_iso},
                  on_fail=InvalidPhase("Registration is closed.")),
        db.update(keys.user_pk(uid), keys.PROFILE, "ADD participatingActive :m1",
                  condition="participatingActive > :zero", values={":m1": -1, ":zero": 0},
                  on_fail=InvalidPhase()),
        db.put(audit.audit_item(exchange_id, "PARTICIPANT_WITHDREW", uid, {"participantId": pid})),
    ])
    logger.info("participant withdrew", extra={"exchangeId": exchange_id})
    return {"exchangeId": exchange_id, "participantId": pid, "status": "withdrawn"}


PLANNING_STATUSES = (sm.PLANNING, sm.DRAW_READY, sm.RESOLUTION_PENDING)


def _withdraw_during_planning(exchange_id: str, uid: str, pid: str, meta: dict, body: WithdrawBody) -> dict:
    """Phase 2 withdrawal (design §3.3, §7.5): mark the draw stale and let the engine redraw."""
    pk = keys.ex_pk(exchange_id)
    part = db.get(pk, keys.part_sk(pid))
    if part["status"] == "withdrawn":
        return {"exchangeId": exchange_id, "participantId": pid, "status": "withdrawn"}
    if part["status"] != "active":
        raise InvalidPhase("You're not an active participant.")
    if meta["planningDeadline"] <= clock.now_iso():
        raise InvalidPhase("Assignments are being locked, so you can no longer withdraw.")

    now_iso = clock.now_iso()
    part_set = "SET #status = :withdrawn, withdrawnAt = :now"
    part_values = {":withdrawn": "withdrawn", ":now": now_iso, ":active": "active"}
    if body.reason:
        part_set += ", withdrawalReason = :reason"
        part_values[":reason"] = body.reason
    statuses = {f":st{i}": s for i, s in enumerate(PLANNING_STATUSES)}
    db.transact([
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
        db.put(audit.audit_item(exchange_id, "PARTICIPANT_WITHDREW", uid, {"participantId": pid,
                                                                          "phase": "planning"})),
        db.put(events.engine_event(exchange_id, "PARTICIPANT_WITHDREW", {"participantId": pid},
                                   correlation_id=_correlation_id(), dedup_id=f"{exchange_id}-withdrew-{pid}")),
    ])
    # An open consent round no longer applies to the new participant set (design §3.3 step 4); the
    # engine starts a new cycle. Best effort: if the engine closed the round meanwhile, nothing to do.
    c, r = int(meta.get("activeCycle") or 0), int(meta.get("activeRound") or 0)
    if c and r:
        try:
            db.table().update_item(Key={"PK": pk, "SK": keys.round_sk(c, r)},
                                   UpdateExpression="SET #s = :sup, closedAt = :now",
                                   ConditionExpression="#s = :open", ExpressionAttributeNames={"#s": "status"},
                                   ExpressionAttributeValues={":sup": "superseded", ":open": "awaiting_consent",
                                                              ":now": now_iso})
        except Exception as exc:
            if not db.is_conditional_failure(exc):
                raise
    logger.info("participant withdrew during planning", extra={"exchangeId": exchange_id})
    return {"exchangeId": exchange_id, "participantId": pid, "status": "withdrawn",
            "message": "You've withdrawn. The draw is being updated for everyone else."}


def _correlation_id() -> str | None:
    try:
        return app.current_event.request_context.request_id
    except AttributeError:
        return None


@logger.inject_lambda_context(correlation_id_path=correlation_paths.API_GATEWAY_HTTP)
@tracer.capture_lambda_handler
def handler(event, context):
    return app.resolve(event, context)
