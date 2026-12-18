"""UTC time helpers. `now()` can be overridden in tests with `set_now()`."""

from datetime import UTC, datetime, timedelta

_override: datetime | None = None


def now() -> datetime:
    return _override if _override is not None else datetime.now(UTC).replace(microsecond=0)


def set_now(value: datetime | None) -> None:
    """Freeze the clock (tests only). Pass None to unfreeze."""
    global _override
    if value is not None and value.tzinfo is None:
        raise ValueError("set_now() needs a timezone-aware datetime")
    _override = value.astimezone(UTC).replace(microsecond=0) if value is not None else None


def iso(value: datetime) -> str:
    """ISO-8601 UTC with a trailing Z, e.g. 2026-12-15T18:29:59Z (sorts correctly as a string)."""
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def now_iso() -> str:
    return iso(now())


def parse(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timestamp must include a timezone")
    return dt.astimezone(UTC)


def epoch(value: datetime) -> int:
    return int(value.timestamp())


def ttl_in(*, days: float = 0, hours: float = 0) -> int:
    """Epoch seconds for a DynamoDB TTL attribute."""
    return epoch(now() + timedelta(days=days, hours=hours))
