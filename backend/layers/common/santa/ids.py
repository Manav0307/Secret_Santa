"""Identifier generation."""

import secrets
import string

from ulid import ULID

_BASE62 = string.digits + string.ascii_uppercase + string.ascii_lowercase


def new_id() -> str:
    """ULID: unique, URL-safe and time-sortable."""
    return str(ULID())


def invite_code(length: int = 22) -> str:
    """Unguessable base62 invite code (22 chars is about 131 bits of randomness)."""
    return "".join(secrets.choice(_BASE62) for _ in range(length))
