"""fn-api-me: health check, my profile and my exchanges (design §3.1).

Routes: GET /health, GET /me, PATCH /me (with display-name propagation), GET /me/exchanges,
GET /me/notifications, POST /me/notifications/{notificationId}/read, DELETE /me (account deletion).
"""

import base64
import binascii
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from aws_lambda_powertools import Tracer
from aws_lambda_powertools.logging import correlation_paths
from botocore.exceptions import ClientError
from pydantic import Field, field_validator, model_validator

from santa import api, auth, clock, config, db, events, keys, pagination, profiles, views
from santa import state_machine as sm
from santa.errors import AccountInUse, AlreadyExists, NotFound, ValidationError
from santa.log import get_logger
from santa.models import StrictModel

logger = get_logger()
tracer = Tracer()
app = api.create_app()
_VALID_ZONES = available_timezones()


class PatchMe(StrictModel):
    displayName: str | None = Field(default=None, min_length=1, max_length=profiles.MAX_DISPLAY_NAME)
    timezone: str | None = Field(default=None, max_length=64)
    emailNotifications: bool | None = None

    @field_validator("timezone")
    @classmethod
    def _valid_zone(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if value not in _VALID_ZONES:
            raise ValueError("must be a valid IANA time zone, e.g. Asia/Kolkata")
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("must be a valid IANA time zone, e.g. Asia/Kolkata") from None
        return value

    @model_validator(mode="after")
    def _not_empty(self):
        if self.displayName is None and self.timezone is None and self.emailNotifications is None:
            raise ValueError("provide at least one of displayName, timezone, emailNotifications")
        return self


def _uid() -> str:
    uid = auth.user_id(app.current_event)
    logger.append_keys(userId=uid)
    return uid


def _profile_view(item: dict) -> dict:
    return {
        "userId": item["userId"],
        "email": item.get("email"),
        "displayName": item["displayName"],
        "timezone": item.get("timezone", "UTC"),
        "emailNotifications": item.get("emailNotifications", True),
        "limits": {
            "organizedActive": item.get("organizedActive", 0),
            "organizedMax": config.MAX_ORGANIZED_ACTIVE,
            "participatingActive": item.get("participatingActive", 0),
            "participatingMax": config.MAX_PARTICIPATING_ACTIVE,
        },
        "createdAt": item.get("createdAt"),
        "updatedAt": item.get("updatedAt"),
    }


def _ensure_profile(uid: str) -> dict:
    return profiles.ensure_profile(uid, auth.claims(app.current_event))


def _exchange_id_of(entry: dict) -> str:
    return entry["GSI1SK"].rsplit("#", 1)[-1]


def _all_gsi1(uid: str, prefix: str) -> list[dict]:
    items, start = [], None
    while True:
        page, start = db.query_prefix(keys.user_pk(uid), prefix, index="GSI1", start_key=start)
        items += page
        if not start:
            return items


def _propagate_display_name(uid: str, name: str) -> int:
    """Copy my new name to my participant items and organizer copies in non-terminal exchanges (§3.1)."""
    parts = _all_gsi1(uid, "PART#")
    organized = _all_gsi1(uid, "ORG#")
    ex_ids = {_exchange_id_of(e) for e in parts + organized}
    metas = db.batch_get([(keys.ex_pk(x), keys.META) for x in ex_ids]) if ex_ids else {}
    live = {x for x in ex_ids if (m := metas.get((keys.ex_pk(x), keys.META))) and m["status"] not in sm.TERMINAL}

    targets = [(p["PK"], p["SK"], "displayName") for p in parts if _exchange_id_of(p) in live]
    targets += [(keys.ex_pk(_exchange_id_of(o)), keys.META, "organizerName")
                for o in organized if _exchange_id_of(o) in live]
    updated = 0
    for pk, sk, attr in targets:
        try:
            db.table().update_item(Key={"PK": pk, "SK": sk}, UpdateExpression="SET #a = :n",
                                   ConditionExpression="attribute_exists(PK)",
                                   ExpressionAttributeNames={"#a": attr}, ExpressionAttributeValues={":n": name})
            updated += 1
        except ClientError as exc:
            if not db.is_conditional_failure(exc):
                raise
    return updated


@app.get("/health")
def health():
    return {"status": "ok", "stage": config.STAGE}


@app.get("/me")
def get_me():
    return _profile_view(_ensure_profile(_uid()))


@app.patch("/me")
def patch_me():
    uid = _uid()
    body = api.parse_body(app, PatchMe)
    old = _ensure_profile(uid)

    changes = body.model_dump(exclude_none=True)
    changes["updatedAt"] = clock.now_iso()
    names = {f"#f{i}": k for i, k in enumerate(changes)}
    values = {f":v{i}": v for i, v in enumerate(changes.values())}
    expr = "SET " + ", ".join(f"#f{i} = :v{i}" for i in range(len(changes)))
    resp = db.table().update_item(
        Key={"PK": keys.user_pk(uid), "SK": keys.PROFILE},
        UpdateExpression=expr,
        ConditionExpression="attribute_exists(PK)",
        ExpressionAttributeNames=names,
        ExpressionAttributeValues=values,
        ReturnValues="ALL_NEW",
    )
    copies = 0
    if body.displayName is not None and body.displayName != old.get("displayName"):
        copies = _propagate_display_name(uid, body.displayName)
    logger.info("profile updated", extra={"fields": sorted(k for k in changes if k != "updatedAt"),
                                          "nameCopiesUpdated": copies})
    return _profile_view(resp["Attributes"])


@app.get("/me/exchanges")
def my_exchanges():
    uid = _uid()
    pk = keys.user_pk(uid)
    raw_limit = api.query_param(app, "limit") or "20"
    if not raw_limit.isdigit() or not 1 <= int(raw_limit) <= 50:
        raise ValidationError("limit must be between 1 and 50.")
    start = pagination.decode(api.query_param(app, "cursor"), {"GSI1PK": pk})
    entries, last = db.query_prefix(pk, index="GSI1", limit=int(raw_limit), forward=False, start_key=start)

    ex_ids = list(dict.fromkeys(_exchange_id_of(e) for e in entries))
    metas = db.batch_get([(keys.ex_pk(x), keys.META) for x in ex_ids]) if ex_ids else {}
    # For exchanges I organize, find whether I also take part (my PART entry may be on another page).
    org_ids = [_exchange_id_of(e) for e in entries if e["GSI1SK"].startswith("ORG#")]
    members = db.batch_get([(keys.ex_pk(x), keys.member_sk(uid)) for x in org_ids]) if org_ids else {}
    part_keys = [(keys.ex_pk(x), keys.part_sk(m["participantId"]))
                 for x in org_ids if (m := members.get((keys.ex_pk(x), keys.member_sk(uid))))]
    org_parts = db.batch_get(part_keys) if part_keys else {}
    org_part_by_ex = {item["PK"].removeprefix("EX#"): item for item in org_parts.values()}

    out = []
    for e in entries:
        ex_id = _exchange_id_of(e)
        meta = metas.get((keys.ex_pk(ex_id), keys.META))
        if not meta:
            continue
        is_org = meta.get("organizerId") == uid
        if e["GSI1SK"].startswith("PART#"):
            if is_org:
                continue  # shown once, through its ORG# entry
            part = e
        else:
            part = org_part_by_ex.get(ex_id)
        out.append({
            "id": ex_id,
            "name": meta["name"],
            "status": meta["status"],
            "phaseLabel": views.PHASE_LABELS.get(meta["status"], meta["status"]),
            "role": "organizer" if is_org else "participant",
            "participantId": part["participantId"] if part else None,
            "participationStatus": part["status"] if part else None,
            "deadlines": views.deadlines(meta),
            "counts": {"joined": meta.get("joinedCount", 0), "active": meta.get("activeCount", 0)},
            "budget": views.budget(meta),
            "terminalReason": meta.get("terminalReason"),
        })
    return {"items": out, "nextCursor": pagination.encode(last)}


# ---------------------------------------------------------------- account deletion (§3.1)
@app.delete("/me")
def delete_me():
    """Blocked while I organize a running exchange or take part in a FINALIZED one. Otherwise 202:
    the engine withdraws me (with redraws), erases my data and deletes my login."""
    uid = _uid()
    profile = db.get(keys.user_pk(uid), keys.PROFILE) or _ensure_profile(uid)
    if profile.get("deletedAt"):
        return api.json_response({"status": "deleted"}, 202)
    if not profile.get("deletionRequestedAt"):
        organized, parts = _all_gsi1(uid, "ORG#"), _all_gsi1(uid, "PART#")
        ex_ids = {_exchange_id_of(e) for e in organized + parts}
        metas = db.batch_get([(keys.ex_pk(x), keys.META) for x in ex_ids]) if ex_ids else {}

        def status(entry):
            return (metas.get((keys.ex_pk(_exchange_id_of(entry)), keys.META)) or {}).get("status")
        if any(status(o) and status(o) not in sm.TERMINAL for o in organized):
            raise AccountInUse("You organize an exchange that is still running. Cancel it first.")
        if any(status(p) == sm.FINALIZED and p.get("status") == "active" for p in parts):
            raise AccountInUse("You take part in an exchange whose draw is final. "
                               "Report an issue to the organizer instead.")
        try:
            db.transact([
                db.update(keys.user_pk(uid), keys.PROFILE, "SET deletionRequestedAt = :now",
                          condition="attribute_exists(PK) AND attribute_not_exists(deletionRequestedAt)",
                          values={":now": clock.now_iso()}),
                db.put(events.user_engine_event(uid, "ACCOUNT_DELETION", {}, dedup_id=f"{uid}-account-deletion")),
            ])
        except AlreadyExists:
            pass  # requested twice at once: one request is enough
        logger.info("account deletion requested")
    return api.json_response({"status": "deletion_scheduled",
                              "message": "Your account and personal data are being deleted."}, 202)


# ---------------------------------------------------------------- notifications (§3.1)
PAGE_SIZE, UNREAD_WINDOW = 20, 50


def _notification_id(sk: str) -> str:
    """Opaque id for NOTIF#<created>#<id>: always resolved inside the caller's own partition."""
    return base64.urlsafe_b64encode(sk.removeprefix("NOTIF#").encode()).rstrip(b"=").decode()


def _notification_sk(token: str) -> str:
    try:
        created, notif_id = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode().split("#")
        return keys.notif_sk(created, notif_id)
    except (binascii.Error, UnicodeDecodeError, ValueError):
        raise NotFound("Notification not found.") from None


def _notification_view(item: dict) -> dict:
    return {
        "notificationId": _notification_id(item["SK"]),
        "kind": item["kind"],
        "title": item["title"],
        "body": item["body"],
        "exchangeId": item.get("exchangeId"),
        "createdAt": item["createdAt"],
        "read": bool(item.get("readAt")),
    }


@app.get("/me/notifications")
def my_notifications():
    """Newest first, 20 per page. The first page also counts unread items among the latest 50
    in the same single query (`unreadCountCapped` = show "50+")."""
    uid = _uid()
    pk = keys.user_pk(uid)
    cursor = api.query_param(app, "cursor")
    if cursor:
        start = pagination.decode(cursor, {"PK": pk})
        page, last = db.query_prefix(pk, "NOTIF#", limit=PAGE_SIZE, forward=False, start_key=start)
        return {"items": [_notification_view(i) for i in page], "nextCursor": pagination.encode(last),
                "unreadCount": None, "unreadCountCapped": None}
    window, last = db.query_prefix(pk, "NOTIF#", limit=UNREAD_WINDOW, forward=False)
    page = window[:PAGE_SIZE]
    more = len(window) > PAGE_SIZE or bool(last)
    next_key = {"PK": page[-1]["PK"], "SK": page[-1]["SK"]} if page and more else None
    unread = sum(1 for i in window if not i.get("readAt"))
    return {"items": [_notification_view(i) for i in page], "nextCursor": pagination.encode(next_key),
            "unreadCount": unread, "unreadCountCapped": unread == UNREAD_WINDOW and bool(last)}


@app.post("/me/notifications/<notification_id>/read")
def mark_read(notification_id: str):
    uid = _uid()
    pk, sk = keys.user_pk(uid), _notification_sk(notification_id)
    try:
        db.table().update_item(Key={"PK": pk, "SK": sk}, UpdateExpression="SET readAt = :now",
                               ConditionExpression="attribute_exists(PK) AND attribute_not_exists(readAt)",
                               ExpressionAttributeValues={":now": clock.now_iso()})
    except ClientError as exc:
        if not db.is_conditional_failure(exc):
            raise
        if not db.get(pk, sk, consistent=True):
            raise NotFound("Notification not found.") from None
    return {"notificationId": notification_id, "read": True}


@logger.inject_lambda_context(correlation_id_path=correlation_paths.API_GATEWAY_HTTP)
@tracer.capture_lambda_handler
def handler(event, context):
    return app.resolve(event, context)
