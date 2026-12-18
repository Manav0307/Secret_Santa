"""fn-api-wishlist: my wishlist, my assignment and my gift plan (design §3.4).

The only function allowed to read ASSIGN# items (besides the engine). Assignment keys are
built only from the caller's own participant ID (from MEMBER#<jwt.sub>). There is deliberately
no route to read another participant's wishlist directly: a giver sees their recipient's
wishlist through my-assignment.
"""

from decimal import Decimal
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aws_lambda_powertools import Tracer
from aws_lambda_powertools.logging import correlation_paths
from pydantic import Field, field_validator

from santa import api, audit, auth, clock, db, ids, keys, views
from santa import state_machine as sm
from santa.errors import Forbidden, InvalidPhase
from santa.log import get_logger
from santa.models import StrictModel

logger = get_logger()
tracer = Tracer()
app = api.create_app()

MAX_ITEMS = 25


class WishItem(StrictModel):
    id: str | None = Field(default=None, pattern=r"^[0-9A-Za-z]{1,26}$")
    title: str = Field(min_length=1, max_length=120)
    url: str | None = Field(default=None, max_length=2048)
    estimatedPrice: Decimal | None = Field(default=None, ge=0, le=10_000_000, decimal_places=2)
    priority: int | None = Field(default=None, ge=1, le=5)
    notes: str | None = Field(default=None, max_length=500)

    @field_validator("url")
    @classmethod
    def _https_only(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        parsed = urlparse(value)
        if parsed.scheme != "https" or not parsed.netloc or any(c.isspace() or ord(c) < 32 for c in value):
            raise ValueError("must be a valid https:// link")
        return value


class WishlistBody(StrictModel):
    note: str | None = Field(default=None, max_length=1000)
    items: list[WishItem] = Field(default_factory=list, max_length=MAX_ITEMS)


def _uid() -> str:
    uid = auth.user_id(app.current_event)
    logger.append_keys(userId=uid)
    return uid


def _wishlist_view(pid: str, item: dict | None) -> dict:
    if not item:
        return {"participantId": pid, "note": None, "items": [], "updatedAt": None}
    return {"participantId": pid, "note": item.get("note"), "items": item.get("items", []),
            "updatedAt": item.get("updatedAt")}


@app.get("/exchanges/<exchange_id>/wishlist")
def get_wishlist(exchange_id: str):
    access = auth.load_exchange(exchange_id, _uid())
    pid = auth.require_member(access)
    return _wishlist_view(pid, db.get(keys.ex_pk(exchange_id), keys.wish_sk(pid)))


@app.put("/exchanges/<exchange_id>/wishlist")
def put_wishlist(exchange_id: str):
    uid = _uid()
    access = auth.load_exchange(exchange_id, uid)
    pid = auth.require_member(access)
    body = api.parse_body(app, WishlistBody)
    if access.exchange["status"] not in views.WISHLIST_EDIT_STATUSES:
        raise InvalidPhase("The wishlist can't be changed any more.")

    pk, now_iso = keys.ex_pk(exchange_id), clock.now_iso()
    items = []
    for it in body.items:
        entry = it.model_dump(exclude_none=True)
        entry["id"] = entry.get("id") or ids.new_id()
        items.append(entry)
    wishlist = {"PK": pk, "SK": keys.wish_sk(pid), "type": "WISHLIST", "participantId": pid,
                "items": items, "updatedAt": now_iso}
    if body.note:
        wishlist["note"] = body.note

    statuses = views.WISHLIST_EDIT_STATUSES
    db.transact([
        db.put(wishlist),
        db.condition_check(pk, keys.META, f"#status IN ({', '.join(f':s{i}' for i in range(len(statuses)))})",
                           names={"#status": "status"}, values={f":s{i}": s for i, s in enumerate(statuses)},
                           on_fail=InvalidPhase("The wishlist can't be changed any more.")),
        db.condition_check(pk, keys.part_sk(pid), "#status IN (:joined, :active)", names={"#status": "status"},
                           values={":joined": "joined", ":active": "active"},
                           on_fail=InvalidPhase("You're not an active participant.")),
        db.put(audit.audit_item(exchange_id, "WISHLIST_UPDATED", uid, {"itemCount": len(items)})),
    ])
    logger.info("wishlist updated", extra={"exchangeId": exchange_id, "itemCount": len(items)})
    return _wishlist_view(pid, wishlist)


# ---------------------------------------------------------------- my assignment (§3.4)
ASSIGNMENT_STATUSES = (sm.DRAW_READY, sm.RESOLUTION_PENDING, sm.FINALIZED, sm.COMPLETED)


def _local_date(iso: str, tz: str | None) -> str:
    try:
        zone = ZoneInfo(tz or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        zone = ZoneInfo("UTC")
    return clock.parse(iso).astimezone(zone).strftime("%d %b %Y, %H:%M")


def _my_assignment(exchange_id: str, uid: str) -> tuple[dict, str, dict | None, str | None]:
    """The 4-step lookup. Every key is built from MEMBER#<jwt.sub>, never from request input.

    Returns (meta, myPid, assignment item or None, state) where state is None when an
    assignment is available, else one of: not_ready, recalculating, pending_resolution.
    """
    pk = keys.ex_pk(exchange_id)
    access = auth.load_exchange(exchange_id, uid)           # 1+2: MEMBER#<sub> and META (consistent)
    my_pid = auth.require_member(access)
    meta = access.exchange
    if meta["status"] in (sm.CANCELLED, sm.DISMISSED):
        raise InvalidPhase("This exchange has ended without a gift exchange.")
    me = db.get(pk, keys.part_sk(my_pid))
    if not me or me.get("status") != "active":
        raise Forbidden("Only active participants have an assignment.")
    if meta["status"] not in ASSIGNMENT_STATUSES:
        return meta, my_pid, None, "not_ready"
    if meta["status"] == sm.RESOLUTION_PENDING:
        return meta, my_pid, None, "pending_resolution"
    if meta.get("drawStale"):
        return meta, my_pid, None, "recalculating"
    version = int(meta.get("currentDrawVersion") or 0)
    if not version:
        return meta, my_pid, None, "not_ready"
    assignment = db.get(keys.assign_pk(exchange_id, my_pid), keys.draw_sk(version))  # 3
    if not assignment:
        return meta, my_pid, None, "recalculating"
    return meta, my_pid, assignment, None


@app.get("/exchanges/<exchange_id>/my-assignment")
def my_assignment(exchange_id: str):
    meta, _, assignment, state = _my_assignment(exchange_id, _uid())
    if state:
        messages = {
            "not_ready": "The draw hasn't happened yet.",
            "recalculating": "The draw is being updated because someone withdrew. Check back in a moment.",
            "pending_resolution": "The draw needs a few people to agree to a change first.",
        }
        return {"status": state, "message": messages[state]}

    pk, recipient = keys.ex_pk(exchange_id), assignment["recipientPid"]
    found = db.batch_get([(pk, keys.part_sk(recipient)), (pk, keys.wish_sk(recipient))])  # 4
    part = found.get((pk, keys.part_sk(recipient))) or {}
    wish = found.get((pk, keys.wish_sk(recipient)))
    finalized = meta["status"] in (sm.FINALIZED, sm.COMPLETED)
    if finalized:
        message = "This is final. Happy gifting!"
    else:
        message = ("This assignment may change if someone withdraws before "
                   f"{_local_date(meta['planningDeadline'], meta.get('timezone'))}. Do not buy yet.")
    return {
        "status": "ok",
        "isProvisional": not finalized,
        "drawVersion": int(meta["currentDrawVersion"]),
        "recipient": {"participantId": recipient, "displayName": part.get("displayName", "Your recipient")},
        "wishlist": {"note": (wish or {}).get("note"), "items": (wish or {}).get("items", [])},
        "budget": views.budget(meta),
        "exchangeAt": meta["exchangeAt"],
        "purchaseAllowed": meta["status"] == sm.FINALIZED,
        "message": message,
    }


# ---------------------------------------------------------------- gift plan (§3.4)
class GiftPlanBody(StrictModel):
    idea: str | None = Field(default=None, max_length=500)
    store: str | None = Field(default=None, max_length=200)
    link: str | None = Field(default=None, max_length=2048)
    estimatedPrice: Decimal | None = Field(default=None, ge=0, le=10_000_000, decimal_places=2)

    @field_validator("link")
    @classmethod
    def _https_link(cls, value: str | None) -> str | None:
        return WishItem._https_only(value)


GIFT_PLAN_EDIT_STATUSES = (sm.DRAW_READY, sm.FINALIZED)


def _plan_view(recipient: str, plan: dict | None) -> dict:
    plan = plan or {}
    return {"recipientParticipantId": recipient, "idea": plan.get("idea"), "store": plan.get("store"),
            "link": plan.get("link"), "estimatedPrice": plan.get("estimatedPrice"), "updatedAt": plan.get("updatedAt")}


@app.get("/exchanges/<exchange_id>/gift-plan")
def get_gift_plan(exchange_id: str):
    _, my_pid, assignment, state = _my_assignment(exchange_id, _uid())
    if state:
        return {"status": state}
    recipient = assignment["recipientPid"]
    return _plan_view(recipient, db.get(keys.assign_pk(exchange_id, my_pid), keys.plan_sk(recipient)))


@app.put("/exchanges/<exchange_id>/gift-plan")
def put_gift_plan(exchange_id: str):
    uid = _uid()
    body = api.parse_body(app, GiftPlanBody)
    meta, my_pid, assignment, state = _my_assignment(exchange_id, uid)
    if state or meta["status"] not in GIFT_PLAN_EDIT_STATUSES:
        raise InvalidPhase("You can plan your gift once you have an assignment.")
    recipient = assignment["recipientPid"]
    plan = {"PK": keys.assign_pk(exchange_id, my_pid), "SK": keys.plan_sk(recipient), "type": "GIFT_PLAN",
            "exchangeId": exchange_id, **body.model_dump(exclude_none=True), "updatedAt": clock.now_iso()}
    statuses = GIFT_PLAN_EDIT_STATUSES
    db.transact([
        db.put(plan),
        # the draw must not have changed since we looked it up (else the plan would be for an old recipient)
        db.condition_check(keys.ex_pk(exchange_id), keys.META,
                           f"#s IN ({', '.join(f':s{i}' for i in range(len(statuses)))}) "
                           "AND currentDrawVersion = :v AND drawStale = :f",
                           names={"#s": "status"},
                           values={**{f":s{i}": s for i, s in enumerate(statuses)},
                                   ":v": int(meta["currentDrawVersion"]), ":f": False},
                           on_fail=InvalidPhase("Your assignment just changed. Reload and try again.")),
    ])
    logger.info("gift plan saved", extra={"exchangeId": exchange_id})
    return _plan_view(recipient, plan)


@logger.inject_lambda_context(correlation_id_path=correlation_paths.API_GATEWAY_HTTP)
@tracer.capture_lambda_handler
def handler(event, context):
    return app.resolve(event, context)
