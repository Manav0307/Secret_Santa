"""Caller identity and exchange access checks (design §2 request pipeline).

`userId` is always the JWT `sub` claim, validated by the API Gateway JWT authorizer.
Non-members get 404 (not 403) so the API never reveals which exchanges exist.
"""

from dataclasses import dataclass

from santa import db, keys
from santa.errors import Forbidden, InvalidPhase, NotFound, Unauthenticated


def claims(event) -> dict:
    """JWT claims from an APIGatewayProxyEventV2 (Powertools) or a raw HTTP API v2 event dict."""
    if isinstance(event, dict):
        jwt = (event.get("requestContext", {}).get("authorizer") or {}).get("jwt") or {}
        return jwt.get("claims") or {}
    try:
        return event.request_context.authorizer.jwt_claim or {}
    except (AttributeError, KeyError, TypeError):
        return {}


def user_id(event) -> str:
    sub = claims(event).get("sub")
    if not sub or "#" in sub:
        raise Unauthenticated()
    return sub


@dataclass
class ExchangeAccess:
    exchange: dict          # META item
    member: dict | None     # MEMBER#<userId> guard item, if any
    user_id: str

    @property
    def is_organizer(self) -> bool:
        return self.exchange.get("organizerId") == self.user_id

    @property
    def participant_id(self) -> str | None:
        return self.member.get("participantId") if self.member else None


def load_exchange(exchange_id: str, uid: str) -> ExchangeAccess:
    """Consistent-read META + my MEMBER guard in one BatchGetItem. 404 if I'm not involved."""
    try:
        pk = keys.ex_pk(exchange_id)
    except ValueError:
        raise NotFound() from None
    found = db.batch_get([(pk, keys.META), (pk, keys.member_sk(uid))])
    meta = found.get((pk, keys.META))
    member = found.get((pk, keys.member_sk(uid)))
    if meta is None or (member is None and meta.get("organizerId") != uid):
        raise NotFound()
    return ExchangeAccess(exchange=meta, member=member, user_id=uid)


def require_organizer(access: ExchangeAccess) -> None:
    if not access.is_organizer:
        raise Forbidden("Only the organizer can do this.")


def require_member(access: ExchangeAccess) -> str:
    """Return my participant ID; 403 if I'm only the (non-participating) organizer."""
    if not access.member:
        raise Forbidden("Only participants can do this.")
    return access.member["participantId"]


def require_status(access: ExchangeAccess, *statuses: str) -> None:
    if access.exchange.get("status") not in statuses:
        raise InvalidPhase()
