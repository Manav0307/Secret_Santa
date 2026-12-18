"""Idempotency keys for mutating POSTs (design §3 conventions).

Flow: `check()` before doing work; if it returns a stored response, return that. Otherwise add
`record_item()` to the same transaction as the work, so the record exists only if the work was
committed. A concurrent duplicate then fails the transaction's condition and gets 409 ALREADY_EXISTS.
"""

import hashlib
import json
import re

from santa import clock, db, keys
from santa.errors import AlreadyExists, ValidationError

TTL_HOURS = 24
_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def validate_key(key: str | None) -> str | None:
    if key is None:
        return None
    if not _KEY_RE.match(key):
        raise ValidationError("Idempotency-Key must be 8-64 characters: letters, digits, '-' or '_'.")
    return key


def request_hash(method: str, path: str, body: dict | None) -> str:
    raw = json.dumps({"m": method, "p": path, "b": body}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def check(user_id: str, key: str, req_hash: str) -> tuple[int, dict] | None:
    """Return (statusCode, body) of the earlier request with this key, if any."""
    item = db.get(keys.user_pk(user_id), keys.idemp_sk(key))
    if not item or int(item.get("ttl", 0)) < clock.epoch(clock.now()):
        return None
    if item["requestHash"] != req_hash:
        raise ValidationError("This Idempotency-Key was already used for a different request.")
    return int(item["statusCode"]), db.from_dynamo(item["responseBody"])


def record_item(user_id: str, key: str, req_hash: str, status_code: int, body: dict) -> dict:
    """Transaction item that stores the response; fails if another request with the key won."""
    return db.put(
        {
            "PK": keys.user_pk(user_id),
            "SK": keys.idemp_sk(key),
            "type": "IDEMPOTENCY",
            "requestHash": req_hash,
            "statusCode": status_code,
            "responseBody": body,
            "createdAt": clock.now_iso(),
            "ttl": clock.ttl_in(hours=TTL_HOURS),
        },
        condition="attribute_not_exists(PK)",
        on_fail=AlreadyExists("A request with this Idempotency-Key is already being processed."),
    )
