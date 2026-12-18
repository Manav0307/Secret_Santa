import json
import logging

import pytest

from santa import audit, pagination
from santa.errors import ValidationError
from santa.log import REDACTED, RedactingFormatter, redact

KEY = {"PK": "EX#E1", "SK": "AUDIT#2026-12-01T10:00:00Z#A1"}


def test_cursor_round_trip():
    cursor = pagination.encode(KEY)
    assert pagination.decode(cursor, {"PK": "EX#E1"}) == KEY
    assert pagination.encode(None) is None
    assert pagination.decode(None, {"PK": "EX#E1"}) is None


def test_tampered_cursor_is_rejected():
    payload, sig = pagination.encode(KEY).split(".")
    forged = pagination._b64(json.dumps({"PK": "EX#E2", "SK": "AUDIT#x"}).encode())
    with pytest.raises(ValidationError):
        pagination.decode(f"{forged}.{sig}", {"PK": "EX#E2"})
    with pytest.raises(ValidationError):
        pagination.decode(f"{payload}.AAAA", {"PK": "EX#E1"})
    with pytest.raises(ValidationError):
        pagination.decode("garbage", {"PK": "EX#E1"})


def test_cursor_for_another_partition_is_rejected():
    cursor = pagination.encode(KEY)
    with pytest.raises(ValidationError):
        pagination.decode(cursor, {"PK": "EX#OTHER"})


def test_cursor_signed_with_other_key_is_rejected():
    cursor = pagination.encode(KEY)
    pagination.set_key(b"different-key")
    with pytest.raises(ValidationError):
        pagination.decode(cursor, {"PK": "EX#E1"})


def test_audit_item_shape():
    item = audit.audit_item("E1", "EXCHANGE_CREATED", "u1", {"name": "Office party"})
    assert item["PK"] == "EX#E1"
    assert item["SK"].startswith("AUDIT#2026-12-01T10:00:00Z#")
    assert item["actorUserId"] == "u1"
    assert "actorUserId" not in audit.audit_item("E1", "X", None)


@pytest.mark.parametrize("meta", [
    {"assignments": []},
    {"recipientPid": "P2"},
    {"nested": {"rkey": "a#b#c"}},
    {"list": [{"restriction": {}}]},
    {"email": "x@example.com"},
])
def test_audit_rejects_sensitive_metadata(meta):
    with pytest.raises(audit.SensitiveAuditData):
        audit.audit_item("E1", "X", "u1", meta)


def test_redaction_is_recursive():
    data = {"userId": "u1", "recipientPid": "P2", "nested": [{"rkey": "x", "ok": 1}],
            "Authorization": "Bearer abc"}
    assert redact(data) == {"userId": "u1", "recipientPid": REDACTED,
                            "nested": [{"rkey": REDACTED, "ok": 1}], "Authorization": REDACTED}


def test_formatter_redacts_extra_fields():
    formatter = RedactingFormatter()
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "hello", None, None)
    record.assignments = {"P1": "P2"}
    record.exchangeId = "E1"
    out = json.loads(formatter.format(record))
    assert out["assignments"] == REDACTED
    assert out["exchangeId"] == "E1"
