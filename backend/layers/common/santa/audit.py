"""Builder for `AUDIT#` items (design §2, §7.2). Metadata must never contain sensitive data."""

from typing import Any

from santa import clock, ids, keys

# Exact keys (lower-cased) that must never appear in audit metadata.
_FORBIDDEN = {
    "assignment", "assignments", "mapping", "giver", "giverpid", "rkey", "rkeys",
    "restriction", "restrictions", "email", "password", "token",
}
# Any key starting with one of these is forbidden too (recipient, recipientPid, ...).
_FORBIDDEN_PREFIXES = ("recipient",)


class SensitiveAuditData(ValueError):
    pass


def _check(value: Any, path: str = "metadata") -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            low = str(k).lower()
            if low in _FORBIDDEN or low.startswith(_FORBIDDEN_PREFIXES):
                raise SensitiveAuditData(f"forbidden audit key: {path}.{k}")
            _check(v, f"{path}.{k}")
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            _check(v, f"{path}[{i}]")


def audit_item(exchange_id: str, event_type: str, actor_user_id: str | None,
               metadata: dict[str, Any] | None = None) -> dict:
    metadata = metadata or {}
    _check(metadata)
    created, audit_id = clock.now_iso(), ids.new_id()
    item = {
        "PK": keys.ex_pk(exchange_id),
        "SK": keys.audit_sk(created, audit_id),
        "type": "AUDIT",
        "auditId": audit_id,
        "eventType": event_type,
        "metadata": metadata,
        "createdAt": created,
    }
    if actor_user_id:  # absent = system action
        item["actorUserId"] = actor_user_id
    return item
