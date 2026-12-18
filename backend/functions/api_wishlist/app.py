"""fn-api-wishlist: my wishlist (design §3.4). Phase 2 scope: GET/PUT my own wishlist.

my-assignment and gift-plan arrive with the draw engine (Phase 4). There is deliberately no
route to read another participant's wishlist directly.
"""

from decimal import Decimal
from urllib.parse import urlparse

from aws_lambda_powertools import Tracer
from aws_lambda_powertools.logging import correlation_paths
from pydantic import Field, field_validator

from santa import api, audit, auth, clock, db, ids, keys, views
from santa.errors import InvalidPhase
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


@logger.inject_lambda_context(correlation_id_path=correlation_paths.API_GATEWAY_HTTP)
@tracer.capture_lambda_handler
def handler(event, context):
    return app.resolve(event, context)
