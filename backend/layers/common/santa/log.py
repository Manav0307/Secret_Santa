"""Structured JSON logging with redaction (design §7.6, §11.2).

Use `get_logger()` everywhere. Values under sensitive keys are replaced with "[REDACTED]" before
anything is written, however deeply they are nested.
"""

from typing import Any

from aws_lambda_powertools import Logger
from aws_lambda_powertools.logging.formatter import LambdaPowertoolsFormatter

_SENSITIVE_EXACT = {
    "assignments", "assignment", "mapping", "rkey", "rkeys", "restriction", "restrictions",
    "forbiddenedges", "authorization", "token", "idtoken", "accesstoken", "refreshtoken",
    "password", "secret", "secretstring", "email", "giftplan",
}
_SENSITIVE_PREFIXES = ("recipient",)
REDACTED = "[REDACTED]"


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            low = str(k).lower()
            if low in _SENSITIVE_EXACT or low.startswith(_SENSITIVE_PREFIXES):
                out[k] = REDACTED
            else:
                out[k] = redact(v)
        return out
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return value


class RedactingFormatter(LambdaPowertoolsFormatter):
    def serialize(self, log: dict) -> str:
        return super().serialize(redact(log))


_logger: Logger | None = None


def get_logger() -> Logger:
    global _logger
    if _logger is None:
        _logger = Logger(logger_formatter=RedactingFormatter())
    return _logger
