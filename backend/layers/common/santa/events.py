"""Builders for outbox `EVT#` items and in-app `NOTIF#` items (design §1, §7.2).

These return plain item dicts; the caller puts them in its own transaction, so an event is
written if and only if the change that caused it is committed (transactional outbox).
"""

from typing import Any

from santa import clock, ids, keys

EVENT_TTL_DAYS = 7
NOTIF_TTL_DAYS = 90


def engine_event(
    exchange_id: str,
    event_type: str,
    payload: dict[str, Any] | None = None,
    *,
    correlation_id: str | None = None,
    dedup_id: str | None = None,
) -> dict:
    """An exchange-level event for fn-exchange-engine (SQS FIFO group = exchangeId)."""
    created, event_id = clock.now_iso(), ids.new_id()
    return {
        "PK": keys.ex_pk(exchange_id),
        "SK": keys.evt_sk(created, event_id),
        "type": "EVENT",
        "destination": "engine",
        "eventType": event_type,
        "exchangeId": exchange_id,
        "groupId": exchange_id,
        "payload": payload or {},
        "dedupId": dedup_id or event_id,
        "correlationId": correlation_id or event_id,
        "createdAt": created,
        "ttl": clock.ttl_in(days=EVENT_TTL_DAYS),
    }


def user_engine_event(
    user_id: str,
    event_type: str,
    payload: dict[str, Any] | None = None,
    *,
    correlation_id: str | None = None,
    dedup_id: str | None = None,
) -> dict:
    """A user-level event (e.g. ACCOUNT_DELETION); SQS FIFO group = userId."""
    created, event_id = clock.now_iso(), ids.new_id()
    return {
        "PK": keys.user_pk(user_id),
        "SK": keys.evt_sk(created, event_id),
        "type": "EVENT",
        "destination": "engine",
        "eventType": event_type,
        "userId": user_id,
        "groupId": user_id,
        "payload": payload or {},
        "dedupId": dedup_id or event_id,
        "correlationId": correlation_id or event_id,
        "createdAt": created,
        "ttl": clock.ttl_in(days=EVENT_TTL_DAYS),
    }


def notification(
    user_id: str,
    kind: str,
    title: str,
    body: str,
    *,
    exchange_id: str | None = None,
    data: dict[str, Any] | None = None,
    notif_id: str | None = None,
    created_at: str | None = None,
) -> dict:
    """An in-app notification (emailed by fn-notifier). Never names a recipient.

    Pass notif_id + created_at (deterministic) to make a fan-out safe to repeat: the same keys.
    """
    created, notif_id = created_at or clock.now_iso(), notif_id or ids.new_id()
    item = {
        "PK": keys.user_pk(user_id),
        "SK": keys.notif_sk(created, notif_id),
        "type": "NOTIFICATION",
        "notificationId": notif_id,
        "userId": user_id,
        "kind": kind,
        "title": title,
        "body": body,
        "data": data or {},
        "emailStatus": "pending",
        "emailAttempts": 0,
        "createdAt": created,
        "ttl": clock.ttl_in(days=NOTIF_TTL_DAYS),
    }
    if exchange_id:
        item["exchangeId"] = exchange_id
    return item
