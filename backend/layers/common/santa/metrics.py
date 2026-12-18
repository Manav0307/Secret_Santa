"""CloudWatch metrics via Powertools EMF (design §11.2). Disabled in tests (POWERTOOLS_METRICS_DISABLED)."""

from aws_lambda_powertools import Metrics
from aws_lambda_powertools.metrics import MetricUnit

NAMESPACE = "SecretSanta"
_metrics: Metrics | None = None


def get_metrics() -> Metrics:
    global _metrics
    if _metrics is None:
        _metrics = Metrics(namespace=NAMESPACE)
    return _metrics


def count(name: str, value: int = 1) -> None:
    get_metrics().add_metric(name=name, unit=MetricUnit.Count, value=value)


def millis(name: str, value: float) -> None:
    get_metrics().add_metric(name=name, unit=MetricUnit.Milliseconds, value=value)
