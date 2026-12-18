"""HMAC-signed pagination cursors (design §3 conventions, §7.6).

A cursor is base64url(JSON LastEvaluatedKey) + "." + base64url(HMAC-SHA256). On decode the
server checks the signature and that the cursor belongs to the partition being queried.
"""

import base64
import hashlib
import hmac
import json

import boto3

from santa import config
from santa.errors import ValidationError

_key: bytes | None = None


def set_key(key: bytes | None) -> None:
    """Override the signing key (tests only)."""
    global _key
    _key = key


def _signing_key() -> bytes:
    global _key
    if _key is None:  # loaded once per Lambda container, then cached
        secret = boto3.client("secretsmanager").get_secret_value(SecretId=config.CURSOR_SECRET_ID)
        _key = secret["SecretString"].encode()
    return _key


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def encode(last_key: dict | None) -> str | None:
    if not last_key:
        return None
    payload = json.dumps(last_key, sort_keys=True, separators=(",", ":")).encode()
    sig = hmac.new(_signing_key(), payload, hashlib.sha256).digest()
    return f"{_b64(payload)}.{_b64(sig)}"


def decode(cursor: str | None, expected: dict[str, str]) -> dict | None:
    """Return the ExclusiveStartKey, or raise ValidationError for a bad or foreign cursor.

    `expected` maps key attributes to the values the cursor must have, e.g. {"PK": "EX#123"}
    or {"GSI1PK": "USER#abc"}.
    """
    if not cursor:
        return None
    try:
        payload_b64, sig_b64 = cursor.split(".", 1)
        payload = _unb64(payload_b64)
        sig = _unb64(sig_b64)
    except (ValueError, TypeError):
        raise ValidationError("Invalid cursor.") from None
    good = hmac.new(_signing_key(), payload, hashlib.sha256).digest()
    if not hmac.compare_digest(sig, good):
        raise ValidationError("Invalid cursor.")
    try:
        key = json.loads(payload)
    except ValueError:
        raise ValidationError("Invalid cursor.") from None
    if not isinstance(key, dict) or any(key.get(k) != v for k, v in expected.items()):
        raise ValidationError("Invalid cursor.")
    return key
