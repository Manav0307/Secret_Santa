"""Test helpers: call API Lambda handlers like API Gateway would, and seed users."""

import json
import threading

from santa import db, keys, profiles
from tests.conftest import FakeContext, claims_for, http_event, load_function

_local = threading.local()


class Api:
    """Calls one function's handler. Each thread gets its own module instance (Powertools'
    resolver keeps the current event on the app object, so it isn't shared across threads)."""

    def __init__(self, name: str):
        self.name = name

    def _module(self):
        mods = getattr(_local, "mods", None)
        if mods is None:
            mods = _local.mods = {}
        if self.name not in mods:
            mods[self.name] = load_function(self.name)
        return mods[self.name]

    def call(self, method: str, path: str, user: str | None = None, body=None, headers=None, query=None):
        claims = claims_for(user) if user else None
        resp = self._module().handler(
            http_event(method, path, body=body, claims=claims, headers=headers, query=query), FakeContext())
        payload = json.loads(resp["body"]) if resp.get("body") else {}
        return resp["statusCode"], payload, {k.lower(): v for k, v in (resp.get("headers") or {}).items()}


EXCHANGES = Api("api_exchanges")
MEMBERSHIP = Api("api_membership")
WISHLIST = Api("api_wishlist")
RESTRICTIONS = Api("api_restrictions")
ME = Api("api_me")


def make_user(user_id: str, name: str | None = None, **counters) -> dict:
    item = profiles.new_profile_item(user_id, f"{user_id}@example.com", name or user_id.title())
    item.update(counters)
    db.table().put_item(Item=item)
    return item


def create_body(**overrides) -> dict:
    body = {
        "name": "Office Party",
        "budgetMin": 500, "budgetMax": 1000, "currency": "INR",
        "timezone": "Asia/Kolkata",
        "schedule": {"registrationDurationHours": 120, "planningDurationHours": 96,
                     "exchangeAt": "2026-12-25T12:00:00Z", "drawAutoStartHours": 24},
        "maxParticipants": 50,
        "consentWindowHours": 24,
        "organizerParticipates": True,
    }
    for k, v in overrides.items():
        if k in body["schedule"]:
            body["schedule"][k] = v
        else:
            body[k] = v
    return body


def create_exchange(organizer: str = "org", **overrides) -> dict:
    status, body, _ = EXCHANGES.call("POST", "/exchanges", organizer, create_body(**overrides))
    assert status == 201, body
    return body


def join(user: str, code: str):
    return MEMBERSHIP.call("POST", f"/invites/{code}/join", user)


def join_and_confirm(user: str, exchange: dict) -> str:
    status, body, _ = join(user, exchange["inviteCode"])
    assert status in (200, 201), body
    status, body, _ = MEMBERSHIP.call("POST", f"/exchanges/{exchange['id']}/confirm", user)
    assert status == 200, body
    return body["participantId"]


def meta(exchange_id: str) -> dict:
    return db.get(keys.ex_pk(exchange_id), keys.META)


def items(exchange_id: str, prefix: str) -> list[dict]:
    out, start = [], None
    while True:
        page, start = db.query_prefix(keys.ex_pk(exchange_id), prefix, start_key=start, consistent=True)
        out += page
        if not start:
            return out


def profile(user_id: str) -> dict:
    return db.get(keys.user_pk(user_id), keys.PROFILE)
