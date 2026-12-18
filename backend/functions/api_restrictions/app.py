"""fn-api-restrictions: my own restrictions (design §3.5, §7.5).

A restriction is a directed edge giver -> recipient that the draw must avoid. Its key always
starts with the caller's own participant ID, so nobody can read or delete someone else's.
Audit entries for restrictions carry no actor, so the organizer can't see who restricts whom.
"""

import base64
import binascii
import re
from typing import Literal

from aws_lambda_powertools import Tracer
from aws_lambda_powertools.logging import correlation_paths
from pydantic import Field

from santa import api, audit, auth, clock, db, keys, views
from santa import state_machine as sm
from santa.errors import AlreadyExists, InvalidPhase, NotFound, RestrictionLimit, ValidationError
from santa.log import get_logger
from santa.models import StrictModel

logger = get_logger()
tracer = Tracer()
app = api.create_app()

MAX_RESTRICTIONS = 3
_PID_RE = re.compile(r"^[0-9A-Za-z]{1,40}$")
NOT_RECEIVE_FROM, NOT_GIVE_TO = "NOT_RECEIVE_FROM", "NOT_GIVE_TO"


class CreateRestriction(StrictModel):
    otherParticipantId: str = Field(pattern=r"^[0-9A-Za-z]{1,40}$")
    direction: Literal["NOT_RECEIVE_FROM", "NOT_GIVE_TO"]


def _uid() -> str:
    uid = auth.user_id(app.current_event)
    logger.append_keys(userId=uid)
    return uid


def encode_id(giver: str, recipient: str) -> str:
    return base64.urlsafe_b64encode(f"{giver}#{recipient}".encode()).rstrip(b"=").decode()


def decode_id(restriction_id: str) -> tuple[str, str]:
    try:
        raw = base64.urlsafe_b64decode(restriction_id + "=" * (-len(restriction_id) % 4)).decode()
        giver, recipient = raw.split("#")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        raise NotFound("Restriction not found.") from None
    if not (_PID_RE.match(giver) and _PID_RE.match(recipient)):
        raise NotFound("Restriction not found.")
    return giver, recipient


def _view(r: dict, me: str, names: dict[str, str]) -> dict:
    other = r["giverPid"] if r["recipientPid"] == me else r["recipientPid"]
    return {
        "restrictionId": encode_id(r["giverPid"], r["recipientPid"]),
        "direction": r["direction"],
        "otherParticipantId": other,
        "otherDisplayName": names.get(other),
        "status": r["status"],
        "createdAt": r["createdAt"],
    }


def _names(exchange_id: str, pids: set[str]) -> dict[str, str]:
    pk = keys.ex_pk(exchange_id)
    found = db.batch_get([(pk, keys.part_sk(p)) for p in pids])
    return {item["participantId"]: item["displayName"] for item in found.values()}


def _may_block_draw(exchange_id: str, me: str) -> bool:
    """Hall-condition check for me only: do I still have a possible giver and recipient?"""
    pk = keys.ex_pk(exchange_id)
    parts, start = [], None
    while True:
        page, start = db.query_prefix(pk, "PART#", start_key=start, consistent=True)
        parts += page
        if not start:
            break
    counted = {p["participantId"] for p in parts if p["status"] in views.COUNTED}
    if len(counted) < 3 or me not in counted:
        return False  # more people may still join
    restrictions, start = [], None
    while True:
        page, start = db.query_prefix(pk, "RESTR#", start_key=start, consistent=True)
        restrictions += page
        if not start:
            break
    forbidden = {(r["giverPid"], r["recipientPid"]) for r in restrictions if r.get("status") == "active"}
    others = counted - {me}
    can_receive = any((g, me) not in forbidden for g in others)
    can_give = any((me, rcp) not in forbidden for rcp in others)
    return not (can_receive and can_give)


@app.get("/exchanges/<exchange_id>/restrictions")
def list_restrictions(exchange_id: str):
    access = auth.load_exchange(exchange_id, _uid())
    me = auth.require_member(access)
    items, start = [], None
    while True:
        page, start = db.query_prefix(keys.ex_pk(exchange_id), keys.restr_prefix(me), start_key=start,
                                      consistent=True)
        items += page
        if not start:
            break
    others = {r["giverPid"] if r["recipientPid"] == me else r["recipientPid"] for r in items}
    names = _names(exchange_id, others) if others else {}
    return {"restrictions": [_view(r, me, names) for r in items], "limit": MAX_RESTRICTIONS}


@app.post("/exchanges/<exchange_id>/restrictions")
def create_restriction(exchange_id: str):
    uid = _uid()
    access = auth.load_exchange(exchange_id, uid)
    me = auth.require_member(access)
    body = api.parse_body(app, CreateRestriction)
    if not views.registration_open(access.exchange):
        raise InvalidPhase("Restrictions can only be changed during registration.")
    other = body.otherParticipantId
    if other == me:
        raise ValidationError(details=[{"field": "otherParticipantId", "message": "must be someone else"}])
    pk = keys.ex_pk(exchange_id)
    other_part = db.get(pk, keys.part_sk(other))
    if not other_part or other_part["status"] not in views.COUNTED:
        raise ValidationError(details=[{"field": "otherParticipantId",
                                        "message": "must be a participant of this exchange"}])

    giver, recipient = (other, me) if body.direction == NOT_RECEIVE_FROM else (me, other)
    now_iso = clock.now_iso()
    item = {"PK": pk, "SK": keys.restr_sk(me, giver, recipient), "type": "RESTRICTION",
            "ownerPid": me, "giverPid": giver, "recipientPid": recipient,
            "direction": body.direction, "status": "active", "createdAt": now_iso}

    def _count_fail(old):
        if old and old.get("status") not in views.COUNTED:
            return InvalidPhase("You're not an active participant.")
        return RestrictionLimit(f"You can have at most {MAX_RESTRICTIONS} restrictions.")

    db.transact([
        db.put(item, condition="attribute_not_exists(PK)",
               on_fail=AlreadyExists("You already have this restriction.")),
        db.update(pk, keys.part_sk(me), "ADD restrictionCount :one",
                  condition=("#status IN (:joined, :active) AND "
                             "(attribute_not_exists(restrictionCount) OR restrictionCount < :max)"),
                  names={"#status": "status"},
                  values={":one": 1, ":max": MAX_RESTRICTIONS, ":joined": "joined", ":active": "active"},
                  on_fail=_count_fail),
        db.condition_check(pk, keys.part_sk(other), "#status IN (:joined, :active)", names={"#status": "status"},
                           values={":joined": "joined", ":active": "active"},
                           on_fail=ValidationError(details=[{"field": "otherParticipantId",
                                                             "message": "must be a participant of this exchange"}])),
        db.condition_check(pk, keys.META, "#status = :reg AND registrationDeadline > :now",
                           names={"#status": "status"}, values={":reg": sm.REGISTRATION, ":now": now_iso},
                           on_fail=InvalidPhase("Restrictions can only be changed during registration.")),
        db.put(audit.audit_item(exchange_id, "RESTRICTION_ADDED", None)),  # no actor: privacy
    ])
    logger.info("restriction added", extra={"exchangeId": exchange_id})
    warnings = ["This may make the draw impossible."] if _may_block_draw(exchange_id, me) else []
    view = _view(item, me, {other: other_part["displayName"]})
    return api.json_response({**view, "warnings": warnings}, 201)


@app.delete("/exchanges/<exchange_id>/restrictions/<restriction_id>")
def delete_restriction(exchange_id: str, restriction_id: str):
    uid = _uid()
    access = auth.load_exchange(exchange_id, uid)
    me = auth.require_member(access)
    giver, recipient = decode_id(restriction_id)
    if me not in (giver, recipient):
        raise NotFound("Restriction not found.")
    if not views.registration_open(access.exchange):
        raise InvalidPhase("Restrictions can only be changed during registration.")
    pk, now_iso = keys.ex_pk(exchange_id), clock.now_iso()
    db.transact([
        db.delete(pk, keys.restr_sk(me, giver, recipient), condition="attribute_exists(PK)",
                  on_fail=NotFound("Restriction not found.")),
        db.update(pk, keys.part_sk(me), "ADD restrictionCount :m1", condition="restrictionCount > :zero",
                  values={":m1": -1, ":zero": 0}, on_fail=NotFound("Restriction not found.")),
        db.condition_check(pk, keys.META, "#status = :reg AND registrationDeadline > :now",
                           names={"#status": "status"}, values={":reg": sm.REGISTRATION, ":now": now_iso},
                           on_fail=InvalidPhase("Restrictions can only be changed during registration.")),
        db.put(audit.audit_item(exchange_id, "RESTRICTION_REMOVED", None)),
    ])
    logger.info("restriction removed", extra={"exchangeId": exchange_id})
    return {"restrictionId": restriction_id, "deleted": True}


@logger.inject_lambda_context(correlation_id_path=correlation_paths.API_GATEWAY_HTTP)
@tracer.capture_lambda_handler
def handler(event, context):
    return app.resolve(event, context)
