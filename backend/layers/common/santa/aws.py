"""Cached boto3 clients for non-DynamoDB services. Tests replace them with `set_client()`."""

import boto3
from botocore.config import Config

_cfg = Config(retries={"mode": "standard", "max_attempts": 5})
_clients: dict = {}


def client(name: str):
    if name not in _clients:
        _clients[name] = boto3.client(name, config=_cfg)
    return _clients[name]


def set_client(name: str, obj) -> None:
    """Install a fake client (tests only). Pass None to go back to the real one."""
    if obj is None:
        _clients.pop(name, None)
    else:
        _clients[name] = obj


def scheduler():
    return client("scheduler")


def sqs():
    return client("sqs")


def lambda_():
    return client("lambda")
