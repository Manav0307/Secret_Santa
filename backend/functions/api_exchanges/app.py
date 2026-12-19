"""fn-api-exchanges: create / read / update / cancel exchanges, participants, invites, audit (design §3.2)."""

from datetime import datetime
from decimal import Decimal
from zoneinfo import available_timezones

from aws_lambda_powertools import Tracer
from aws_lambda_powertools.logging import correlation_paths
from pydantic import AwareDatetime, Field, field_validator, model_validator

from santa import (
    api,
    audit,
    auth,
    clock,
    config,
    db,
    events,
    idempotency,
    ids,
    keys,
    metrics,
    pagination,
    profiles,
    views,
)
from santa import schedule as sched
from santa import state_machine as sm
from santa.errors import (
    DeadlinePassed,
    Forbidden,
    InvalidPhase,
    NotFound,
    RateLimited,
    UserLimitReached,
    ValidationError,
    VersionConflict,
)
from santa.log import get_logger
from santa.models import StrictModel

logger = get_logger()
tracer = Tracer()
metrics_ = metrics.get_metrics()
app = api.create_app()

MAX_ROTATIONS_PER_DAY = 10
PLANNING_STATUSES = (sm.REGISTRATION, sm.PLANNING, sm.DRAW_READY, sm.RESOLUTION_PENDING)
Money = Decimal


_ZONES = available_timezones()


def _valid_zone(value: str | None) -> str | None:
    if value is not None and value not in _ZONES:
        raise ValueError("must be a valid IANA time zone, e.g. Asia/Kolkata")
    return value


# ---------------------------------------------------------------- request models
class ScheduleBody(StrictModel):
    registrationDurationHours: float = Field(gt=0)
    planningDurationHours: float = Field(gt=0)
    exchangeAt: AwareDatetime
    drawAutoStartHours: float | None = Field(default=None, ge=0)


class CreateExchange(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=1000)
    budgetMin: Money | None = Field(default=None, ge=0, le=10_000_000, decimal_places=2)
    budgetMax: Money | None = Field(default=None, ge=0, le=10_000_000, decimal_places=2)
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    timezone: str = Field(default="UTC", max_length=64)
    schedule: ScheduleBody
    maxParticipants: int = Field(default=50, ge=3, le=200)
    consentWindowHours: float | None = Field(default=None, gt=0)
    organizerParticipates: bool = True

    @field_validator("timezone")
    @classmethod
    def _tz(cls, value: str) -> str:
        return _valid_zone(value)

    @model_validator(mode="after")
    def _budget_order(self):
        if self.budgetMin is not None and self.budgetMax is not None and self.budgetMin > self.budgetMax:
            raise ValueError("budgetMin must not be greater than budgetMax")
        return self


class PatchExchange(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=1000)
    budgetMin: Money | None = Field(default=None, ge=0, le=10_000_000, decimal_places=2)
    budgetMax: Money | None = Field(default=None, ge=0, le=10_000_000, decimal_places=2)
    registrationDurationHours: float | None = Field(default=None, gt=0)
    planningDurationHours: float | None = Field(default=None, gt=0)
    exchangeAt: AwareDatetime | None = None
    drawAutoStartHours: float | None = Field(default=None, ge=0)
    consentWindowHours: float | None = Field(default=None, gt=0)
    maxParticipants: int | None = Field(default=None, ge=3, le=200)

    @model_validator(mode="after")
    def _not_empty(self):
        if not self.model_dump(exclude_none=True):
            raise ValueError("provide at least one field to change")
        return self


class CancelBody(StrictModel):
    reason: str | None = Field(default=None, min_length=1, max_length=500)


# ---------------------------------------------------------------- helpers
def _uid() -> str:
    uid = auth.user_id(app.current_event)
    logger.append_keys(userId=uid)
    return uid


def _invite_url(code: str) -> str:
    return f"{config.APP_BASE_URL.rstrip('/')}/join/{code}"


def _etag(version) -> dict:
    return {"ETag": f'"{int(version)}"'}


def _limit() -> int:
    raw = api.query_param(app, "limit")
    if raw is None:
        return 20
    if not raw.isdigit() or not 1 <= int(raw) <= 50:
        raise ValidationError("limit must be between 1 and 50.")
    return int(raw)


def _participants(exchange_id: str) -> list[dict]:
    items, start = [], None
    while True:
        page, start = db.query_prefix(keys.ex_pk(exchange_id), "PART#", start_key=start, consistent=True)
        items.extend(page)
        if not start:
            return items


def _view(access: auth.ExchangeAccess) -> dict:
    meta = access.exchange
    part = None
    if access.participant_id:
        part = db.get(keys.ex_pk(meta["exchangeId"]), keys.part_sk(access.participant_id))
    part_status = part.get("status") if part else None
    view = views.summary(meta)
    view["viewer"] = {
        "isOrganizer": access.is_organizer,
        "participantId": access.participant_id,
        "participationStatus": part_status,
        "can": views.viewer_can(meta, access.is_organizer, part_status),
    }
    view["draw"] = views.draw_summary(meta)  # never the mapping
    if access.is_organizer and meta["status"] == sm.REGISTRATION:
        view["inviteCode"] = meta["inviteCode"]
        view["inviteUrl"] = _invite_url(meta["inviteCode"])
    return view


def _require_registration_open(meta: dict) -> None:
    if not views.registration_open(meta):
        raise InvalidPhase("Registration is closed.")


# ---------------------------------------------------------------- POST /exchanges
@app.post("/exchanges")
def create_exchange():
    uid = _uid()
    body = api.parse_body(app, CreateExchange)
    idem_key = idempotency.validate_key(api.header(app, "Idempotency-Key"))
    req_hash = idempotency.request_hash("POST", "/exchanges", body.model_dump(mode="json"))
    if idem_key:
        earlier = idempotency.check(uid, idem_key, req_hash)
        if earlier:
            return api.json_response(earlier[1], earlier[0])

    profile = profiles.ensure_profile(uid, auth.claims(app.current_event))
    now = clock.now()
    now_iso = clock.iso(now)
    s = body.schedule
    plan_half = s.planningDurationHours / 2
    sched_in = sched.ScheduleInput(
        created_at=now,
        registration_h=s.registrationDurationHours,
        planning_h=s.planningDurationHours,
        exchange_at=s.exchangeAt,
        draw_auto_start_h=s.drawAutoStartHours if s.drawAutoStartHours is not None else min(24.0, plan_half),
        consent_window_h=body.consentWindowHours if body.consentWindowHours is not None else min(24.0, plan_half),
    )
    deadlines = sched.validate(sched_in)
    warnings = sched.warnings(sched_in)

    exchange_id, code = ids.new_id(), ids.invite_code()
    pk = keys.ex_pk(exchange_id)
    participates = body.organizerParticipates
    meta = {
        "PK": pk, "SK": keys.META, "type": "EXCHANGE",
        "exchangeId": exchange_id,
        "organizerId": uid,
        "organizerName": profile["displayName"],
        "name": body.name,
        "currency": body.currency,
        "timezone": body.timezone,
        "registrationDurationHours": sched_in.registration_h,
        "planningDurationHours": sched_in.planning_h,
        "drawAutoStartHours": sched_in.draw_auto_start_h,
        "consentWindowHours": sched_in.consent_window_h,
        **deadlines,
        "status": sm.REGISTRATION,
        "inviteCode": code,
        "inviteRotationsToday": 0,
        "maxParticipants": body.maxParticipants,
        "organizerParticipates": participates,
        "joinedCount": 1 if participates else 0,
        "activeCount": 1 if participates else 0,
        "withdrawnCount": 0,
        "currentDrawVersion": 0,
        "nextDrawVersion": 1,
        "drawStale": False,
        "version": 1,
        "createdAt": now_iso,
        "updatedAt": now_iso,
        **keys.gsi1_organizer(uid, now_iso, exchange_id),
    }
    for optional in ("description", "budgetMin", "budgetMax"):
        if getattr(body, optional) is not None:
            meta[optional] = getattr(body, optional)
    meta.update(sm.sweep_keys(meta, sm.REGISTRATION))

    items = [
        db.put(meta, condition="attribute_not_exists(PK)"),
        db.put({"PK": keys.invite_pk(code), "SK": keys.INVITE, "type": "INVITE",
                "exchangeId": exchange_id, "createdAt": now_iso}, condition="attribute_not_exists(PK)"),
    ]

    profile_expr = "ADD organizedActive :one"
    profile_cond = "attribute_exists(PK) AND organizedActive < :maxOrg"
    profile_values = {":one": 1, ":maxOrg": config.MAX_ORGANIZED_ACTIVE}
    participant_id = None
    if participates:
        participant_id = ids.new_id()
        items += [
            db.put({"PK": pk, "SK": keys.member_sk(uid), "type": "MEMBER", "userId": uid,
                    "participantId": participant_id, "joinedAt": now_iso},
                   condition="attribute_not_exists(PK)"),
            db.put({"PK": pk, "SK": keys.part_sk(participant_id), "type": "PARTICIPANT",
                    "participantId": participant_id, "userId": uid, "displayName": profile["displayName"],
                    "status": "active", "restrictionCount": 0, "joinedAt": now_iso, "confirmedAt": now_iso,
                    **keys.gsi1_participant(uid, now_iso, exchange_id)},
                   condition="attribute_not_exists(PK)"),
        ]
        profile_expr += ", participatingActive :one"
        profile_cond += " AND participatingActive < :maxPart"
        profile_values[":maxPart"] = config.MAX_PARTICIPATING_ACTIVE

    def _profile_fail(old):
        if old and old.get("organizedActive", 0) >= config.MAX_ORGANIZED_ACTIVE:
            return UserLimitReached(f"You can organize at most {config.MAX_ORGANIZED_ACTIVE} active exchanges.")
        return UserLimitReached(f"You can take part in at most {config.MAX_PARTICIPATING_ACTIVE} active exchanges.")

    items.append(db.update(keys.user_pk(uid), keys.PROFILE, profile_expr, condition=profile_cond,
                           values=profile_values, on_fail=_profile_fail))
    items.append(db.put(audit.audit_item(exchange_id, "EXCHANGE_CREATED", uid,
                                         {"organizerParticipates": participates,
                                          "maxParticipants": body.maxParticipants})))
    items.append(db.put(events.engine_event(exchange_id, "SCHEDULE_SYNC", {"reason": "created"},
                                            correlation_id=_correlation_id(),
                                            dedup_id=f"{exchange_id}-sync-v1")))

    response = {
        "id": exchange_id, "status": sm.REGISTRATION, "version": 1,
        "participantId": participant_id,
        "inviteCode": code, "inviteUrl": _invite_url(code),
        "deadlines": views.deadlines(meta),
        "warnings": warnings,
    }
    if idem_key:
        items.append(idempotency.record_item(uid, idem_key, req_hash, 201, response))
    db.transact(items)
    metrics.count("ExchangesCreated")
    logger.info("exchange created", extra={"exchangeId": exchange_id})
    return api.json_response(response, 201, _etag(1))


def _correlation_id() -> str | None:
    try:
        return app.current_event.request_context.request_id
    except (AttributeError, KeyError):
        return None


# ---------------------------------------------------------------- GET /exchanges/{id}
@app.get("/exchanges/<exchange_id>")
def get_exchange(exchange_id: str):
    access = auth.load_exchange(exchange_id, _uid())
    return api.json_response(_view(access), 200, _etag(access.exchange["version"]))


# ---------------------------------------------------------------- PATCH /exchanges/{id}
def _parse_if_match() -> int:
    raw = api.header(app, "If-Match")
    if raw is None:
        raise ValidationError("The If-Match header (the exchange version) is required.")
    raw = raw.strip()
    if raw.startswith("W/"):
        raw = raw[2:]
    raw = raw.strip('"')
    if not raw.isdigit():
        raise ValidationError("If-Match must be the exchange version number.")
    return int(raw)


@app.patch("/exchanges/<exchange_id>")
def patch_exchange(exchange_id: str):
    uid = _uid()
    access = auth.load_exchange(exchange_id, uid)
    auth.require_organizer(access)
    meta = access.exchange
    expected = _parse_if_match()
    body = api.parse_body(app, PatchExchange)
    if expected != int(meta["version"]):
        raise VersionConflict()
    status = meta["status"]
    if status in sm.TERMINAL:
        raise InvalidPhase("This exchange has ended and can't be edited.")

    changes = body.model_dump(exclude_none=True)
    now, now_iso, r = clock.now(), clock.now_iso(), sched.rules()
    allowed_statuses = set(sm.NON_TERMINAL)
    deadline_attrs: set[str] = set()

    def editable_until(field: str, deadline_attr: str, statuses) -> None:
        if status not in statuses or meta[deadline_attr] <= now_iso:
            raise DeadlinePassed(f"{field} can't be changed any more: its deadline has passed.",
                                 details={"field": field})
        allowed_statuses.intersection_update(statuses)
        deadline_attrs.add(deadline_attr)

    if "registrationDurationHours" in changes or "maxParticipants" in changes:
        for f in ("registrationDurationHours", "maxParticipants"):
            if f in changes:
                editable_until(f, "registrationDeadline", (sm.REGISTRATION,))
    for f in ("planningDurationHours", "consentWindowHours", "budgetMin", "budgetMax"):
        if f in changes:
            editable_until(f, "planningDeadline", PLANNING_STATUSES)
    if "exchangeAt" in changes:
        editable_until("exchangeAt", "exchangeAt", sm.NON_TERMINAL)
    if "drawAutoStartHours" in changes:
        if meta.get("drawRequestedAt"):
            raise DeadlinePassed("drawAutoStartHours can't be changed: the draw has started.",
                                 details={"field": "drawAutoStartHours"})
        editable_until("drawAutoStartHours", "drawAutoStartAt", (sm.REGISTRATION, sm.PLANNING))

    # Merge and re-validate the whole schedule (§3.2 validation table).
    merged_in = sched.ScheduleInput(
        created_at=clock.parse(meta["createdAt"]),
        registration_h=float(changes.get("registrationDurationHours", meta["registrationDurationHours"])),
        planning_h=float(changes.get("planningDurationHours", meta["planningDurationHours"])),
        exchange_at=changes.get("exchangeAt") or clock.parse(meta["exchangeAt"]),
        draw_auto_start_h=float(changes.get("drawAutoStartHours", meta["drawAutoStartHours"])),
        consent_window_h=float(changes.get("consentWindowHours", meta["consentWindowHours"])),
    )
    try:
        new_deadlines = sched.validate(merged_in, r)
    except ValidationError as exc:
        for d in exc.details:
            d["field"] = d["field"].removeprefix("schedule.")
        raise
    extra_errors = []
    if "registrationDurationHours" in changes:
        if clock.parse(new_deadlines["registrationDeadline"]) < now + sched.hours(r.reg_edit_margin_h):
            extra_errors.append({"field": "registrationDurationHours",
                                 "message": "the new registration deadline must be at least "
                                            f"{sched._fmt(r.reg_edit_margin_h)} from now"})
    if "planningDurationHours" in changes and status != sm.REGISTRATION:
        if clock.parse(new_deadlines["planningDeadline"]) < now + sched.hours(r.plan_edit_margin_h):
            extra_errors.append({"field": "planningDurationHours",
                                 "message": "the new planning deadline must be at least "
                                            f"{sched._fmt(r.plan_edit_margin_h)} from now"})
    if "exchangeAt" in changes and status == sm.FINALIZED:
        if merged_in.exchange_at < now + sched.hours(r.finalized_exchange_margin_h):
            extra_errors.append({"field": "exchangeAt",
                                 "message": f"must be at least {sched._fmt(r.finalized_exchange_margin_h)} from now"})
    if "maxParticipants" in changes and changes["maxParticipants"] < int(meta.get("joinedCount", 0)):
        extra_errors.append({"field": "maxParticipants",
                             "message": "must be at least the number of people who already joined"})
    b_min = changes.get("budgetMin", meta.get("budgetMin"))
    b_max = changes.get("budgetMax", meta.get("budgetMax"))
    if b_min is not None and b_max is not None and Decimal(str(b_min)) > Decimal(str(b_max)):
        extra_errors.append({"field": "budgetMin", "message": "must not be greater than budgetMax"})
    if extra_errors:
        raise ValidationError("The change is invalid.", details=extra_errors)

    # Build the SET list: changed config fields + recomputed deadlines that actually moved.
    sets: dict = {}
    for f, v in changes.items():
        sets[f] = clock.iso(v) if isinstance(v, datetime) else v
    dates_changed = []
    for attr, value in new_deadlines.items():
        if meta.get(attr) != value:
            sets[attr] = value
            dates_changed.append(attr)
    sets["updatedAt"] = now_iso
    sets.update(sm.sweep_keys({**meta, **sets}, status))

    names = {"#version": "version", "#status": "status"}
    values: dict = {":v": expected, ":one": 1}
    if deadline_attrs:
        values[":now"] = now_iso
    set_parts = []
    for i, (attr, value) in enumerate(sets.items()):
        names[f"#s{i}"] = attr
        values[f":s{i}"] = value
        set_parts.append(f"#s{i} = :s{i}")
    status_list = sorted(allowed_statuses)
    for j, st in enumerate(status_list):
        values[f":st{j}"] = st
    cond = [f"#version = :v AND #status IN ({', '.join(f':st{j}' for j in range(len(status_list)))})"]
    for k, attr in enumerate(sorted(deadline_attrs)):
        names[f"#d{k}"] = attr
        cond.append(f"#d{k} > :now")
    if "drawAutoStartHours" in changes:
        cond.append("attribute_not_exists(drawRequestedAt)")
    if "maxParticipants" in changes:
        values[":maxp"] = changes["maxParticipants"]
        cond.append("joinedCount <= :maxp")

    def _meta_fail(old):
        if old is None:
            return NotFound()
        if int(old.get("version", -1)) != expected:
            return VersionConflict()
        if "maxParticipants" in changes and int(old.get("joinedCount", 0)) > changes["maxParticipants"]:
            return ValidationError("maxParticipants must be at least the number of people who already joined.")
        return DeadlinePassed("A deadline passed while you were editing. Reload and try again.")

    new_version = expected + 1
    items = [db.update(keys.ex_pk(exchange_id), keys.META,
                       "SET " + ", ".join(set_parts) + " ADD #version :one",
                       condition=" AND ".join(cond), names=names, values=values, on_fail=_meta_fail),
             db.put(audit.audit_item(exchange_id, "EXCHANGE_UPDATED", uid, {"fields": sorted(changes)}))]
    if dates_changed:
        items.append(db.put(events.engine_event(exchange_id, "SCHEDULE_SYNC", {"changed": sorted(dates_changed)},
                                                correlation_id=_correlation_id(),
                                                dedup_id=f"{exchange_id}-sync-v{new_version}")))
    if dates_changed or {"budgetMin", "budgetMax"} & changes.keys():
        items.append(db.put(events.engine_event(exchange_id, "NOTIFY_ALL",
                                                {"kind": "schedule_changed", "fields": sorted(changes)},
                                                correlation_id=_correlation_id(),
                                                dedup_id=f"{exchange_id}-notify-v{new_version}")))
    db.transact(items)
    logger.info("exchange updated", extra={"exchangeId": exchange_id, "fields": sorted(changes)})
    access = auth.load_exchange(exchange_id, uid)
    return api.json_response(_view(access), 200, _etag(access.exchange["version"]))


# ---------------------------------------------------------------- POST /exchanges/{id}/cancel
@app.post("/exchanges/<exchange_id>/cancel")
def cancel_exchange(exchange_id: str):
    uid = _uid()
    access = auth.load_exchange(exchange_id, uid)
    auth.require_organizer(access)
    body = api.parse_body(app, CancelBody)
    meta = access.exchange
    if meta["status"] in sm.TERMINAL:
        raise InvalidPhase("This exchange has already ended.")
    if meta["status"] == sm.FINALIZED and not body.reason:
        raise ValidationError("A reason is required to cancel a finalized exchange.",
                              details=[{"field": "reason", "message": "required in the purchase phase"}])
    extra = {"cancelReason": body.reason} if body.reason else None
    db.transact(sm.transition(meta, sm.CANCELLED, actor_user_id=uid, reason="CANCELLED_BY_ORGANIZER",
                              extra_set=extra, correlation_id=_correlation_id()))
    logger.info("exchange cancelled", extra={"exchangeId": exchange_id})
    return {"id": exchange_id, "status": sm.CANCELLED}


# ---------------------------------------------------------------- participants
@app.get("/exchanges/<exchange_id>/participants")
def list_participants(exchange_id: str):
    access = auth.load_exchange(exchange_id, _uid())
    organizer_id = access.exchange["organizerId"]
    out = []
    for p in _participants(exchange_id):
        if p["status"] == "removed" and not access.is_organizer:
            continue
        out.append({
            "participantId": p["participantId"],
            "displayName": p["displayName"],
            "status": p["status"],
            "isOrganizer": p.get("userId") == organizer_id,
            "isMe": p["participantId"] == access.participant_id,
        })
    out.sort(key=lambda x: (x["status"] not in views.COUNTED, x["displayName"].lower()))
    return {"participants": out}


@app.delete("/exchanges/<exchange_id>/participants/<participant_id>")
def remove_participant(exchange_id: str, participant_id: str):
    uid = _uid()
    access = auth.load_exchange(exchange_id, uid)
    auth.require_organizer(access)
    meta = access.exchange
    _require_registration_open(meta)
    try:
        part = db.get(keys.ex_pk(exchange_id), keys.part_sk(participant_id))
    except ValueError:
        part = None
    if not part:
        raise NotFound("Participant not found.")
    if part.get("userId") == uid:
        raise Forbidden("Use withdraw to leave your own exchange.")
    prev = part["status"]
    if prev == "removed":
        return {"participantId": participant_id, "status": "removed"}
    if prev not in ("joined", "active", "withdrawn"):
        raise InvalidPhase()

    pk, now_iso = keys.ex_pk(exchange_id), clock.now_iso()
    items = [db.update(pk, keys.part_sk(participant_id),
                       "SET #status = :removed, removedAt = :now",
                       condition="#status = :prev", names={"#status": "status"},
                       values={":removed": "removed", ":now": now_iso, ":prev": prev},
                       on_fail=VersionConflict("The participant changed. Reload and try again."))]
    meta_cond = "#status = :reg AND registrationDeadline > :now"
    meta_values = {":reg": sm.REGISTRATION, ":now": now_iso}
    if prev in views.COUNTED:
        adds = "joinedCount :m1" + (", activeCount :m1" if prev == "active" else "")
        items.append(db.update(pk, keys.META, f"ADD {adds}", condition=meta_cond,
                               names={"#status": "status"}, values={**meta_values, ":m1": -1},
                               on_fail=InvalidPhase("Registration is closed.")))
        items.append(db.update(keys.user_pk(part["userId"]), keys.PROFILE, "ADD participatingActive :m1",
                               condition="participatingActive > :zero", values={":m1": -1, ":zero": 0},
                               on_fail=InvalidPhase()))
    else:
        items.append(db.condition_check(pk, keys.META, meta_cond, names={"#status": "status"},
                                        values=meta_values, on_fail=InvalidPhase("Registration is closed.")))
    items.append(db.put(audit.audit_item(exchange_id, "PARTICIPANT_REMOVED", uid,
                                         {"participantId": participant_id})))
    db.transact(items)
    logger.info("participant removed", extra={"exchangeId": exchange_id})
    return {"participantId": participant_id, "status": "removed"}


# ---------------------------------------------------------------- invite rotation
@app.post("/exchanges/<exchange_id>/invite/rotate")
def rotate_invite(exchange_id: str):
    uid = _uid()
    access = auth.load_exchange(exchange_id, uid)
    auth.require_organizer(access)
    meta = access.exchange
    _require_registration_open(meta)
    if int(meta.get("inviteRotationsToday", 0)) >= MAX_ROTATIONS_PER_DAY:
        raise RateLimited(f"You can rotate the invite link at most {MAX_ROTATIONS_PER_DAY} times a day.")

    old_code, new_code, now_iso = meta["inviteCode"], ids.invite_code(), clock.now_iso()

    def _meta_fail(old):
        if old and int(old.get("inviteRotationsToday", 0)) >= MAX_ROTATIONS_PER_DAY:
            return RateLimited(f"You can rotate the invite link at most {MAX_ROTATIONS_PER_DAY} times a day.")
        if old and old.get("inviteCode") != old_code:
            return VersionConflict("The invite link was just changed. Reload and try again.")
        return InvalidPhase("Registration is closed.")

    db.transact([
        db.delete(keys.invite_pk(old_code), keys.INVITE, condition="attribute_exists(PK)",
                  on_fail=VersionConflict("The invite link was just changed. Reload and try again.")),
        db.put({"PK": keys.invite_pk(new_code), "SK": keys.INVITE, "type": "INVITE",
                "exchangeId": exchange_id, "createdAt": now_iso}, condition="attribute_not_exists(PK)"),
        db.update(keys.ex_pk(exchange_id), keys.META,
                  "SET inviteCode = :new, updatedAt = :now ADD inviteRotationsToday :one",
                  condition=("#status = :reg AND registrationDeadline > :now AND inviteCode = :old AND "
                             "(attribute_not_exists(inviteRotationsToday) OR inviteRotationsToday < :max)"),
                  names={"#status": "status"},
                  values={":new": new_code, ":old": old_code, ":now": now_iso, ":one": 1,
                          ":reg": sm.REGISTRATION, ":max": MAX_ROTATIONS_PER_DAY},
                  on_fail=_meta_fail),
        db.put(audit.audit_item(exchange_id, "INVITE_ROTATED", uid)),
    ])
    logger.info("invite rotated", extra={"exchangeId": exchange_id})
    return {"inviteCode": new_code, "inviteUrl": _invite_url(new_code)}


# ---------------------------------------------------------------- audit trail
@app.get("/exchanges/<exchange_id>/audit")
def get_audit(exchange_id: str):
    access = auth.load_exchange(exchange_id, _uid())
    auth.require_organizer(access)
    pk = keys.ex_pk(exchange_id)
    start = pagination.decode(api.query_param(app, "cursor"), {"PK": pk})
    items, last = db.query_prefix(pk, "AUDIT#", forward=False, limit=_limit(), start_key=start)
    names = {p["userId"]: p["displayName"] for p in _participants(exchange_id) if p.get("userId")}
    names.setdefault(access.exchange["organizerId"], access.exchange.get("organizerName"))
    return {
        "items": [{
            "id": a["auditId"],
            "eventType": a["eventType"],
            "actorName": names.get(a["actorUserId"], "Someone") if a.get("actorUserId") else "System",
            "metadata": a.get("metadata", {}),
            "createdAt": a["createdAt"],
        } for a in items],
        "nextCursor": pagination.encode(last),
    }


@metrics_.log_metrics
@logger.inject_lambda_context(correlation_id_path=correlation_paths.API_GATEWAY_HTTP)
@tracer.capture_lambda_handler
def handler(event, context):
    return app.resolve(event, context)
