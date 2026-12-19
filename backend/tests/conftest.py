"""Test setup: DynamoDB Local, a fixed clock, fake JWT claims and Lambda event builders.

Environment variables are set *before* any santa module is imported, so tests can never
touch real AWS resources.
"""

import importlib.util
import json
import os
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

BACKEND = Path(__file__).resolve().parents[1]

os.environ.update({
    "STAGE": "test",
    "TABLE_NAME": "SecretSanta-test",
    "DYNAMODB_ENDPOINT": os.environ.get("DYNAMODB_ENDPOINT", "http://localhost:8000"),
    "AWS_DEFAULT_REGION": "ap-southeast-2",
    "AWS_ACCESS_KEY_ID": "test",
    "AWS_SECRET_ACCESS_KEY": "test",
    "POWERTOOLS_SERVICE_NAME": "secret-santa-test",
    "POWERTOOLS_TRACE_DISABLED": "1",
    "POWERTOOLS_METRICS_DISABLED": "true",
    "POWERTOOLS_LOG_LEVEL": "WARNING",
    "AWS_CONFIG_FILE": str(BACKEND / "tests" / ".no-aws-config"),
    "AWS_SHARED_CREDENTIALS_FILE": str(BACKEND / "tests" / ".no-aws-credentials"),
})
os.environ.pop("AWS_PROFILE", None)
sys.path.insert(0, str(BACKEND / "layers" / "common"))
sys.path.append(str(BACKEND / "solver"))  # solver/app.py imports relax lazily, as in the image

from santa import clock, db, pagination  # noqa: E402

FIXED_NOW = datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC)


def table_definition(name: str) -> dict:
    """Same keys and indexes as template.yaml (Table resource)."""
    return {
        "TableName": name,
        "BillingMode": "PAY_PER_REQUEST",
        "AttributeDefinitions": [
            {"AttributeName": a, "AttributeType": "S"}
            for a in ("PK", "SK", "GSI1PK", "GSI1SK", "GSI2PK", "GSI2SK")
        ],
        "KeySchema": [{"AttributeName": "PK", "KeyType": "HASH"}, {"AttributeName": "SK", "KeyType": "RANGE"}],
        "GlobalSecondaryIndexes": [
            {"IndexName": "GSI1",
             "KeySchema": [{"AttributeName": "GSI1PK", "KeyType": "HASH"},
                           {"AttributeName": "GSI1SK", "KeyType": "RANGE"}],
             "Projection": {"ProjectionType": "ALL"}},
            {"IndexName": "GSI2",
             "KeySchema": [{"AttributeName": "GSI2PK", "KeyType": "HASH"},
                           {"AttributeName": "GSI2SK", "KeyType": "RANGE"}],
             "Projection": {"ProjectionType": "KEYS_ONLY"}},
        ],
    }


@pytest.fixture(scope="session")
def ddb_table():
    client = db.client()
    name = os.environ["TABLE_NAME"]
    try:
        existing = client.list_tables()["TableNames"]
    except Exception as exc:  # pragma: no cover
        pytest.fail(f"DynamoDB Local is not reachable on {os.environ['DYNAMODB_ENDPOINT']} "
                    f"(run `docker compose up -d` in backend/): {exc}")
    if name in existing:
        client.delete_table(TableName=name)
        client.get_waiter("table_not_exists").wait(TableName=name)
    client.create_table(**table_definition(name))
    client.get_waiter("table_exists").wait(TableName=name)
    yield db.table()


@pytest.fixture
def table(ddb_table):
    """A clean table for each test."""
    scan = ddb_table.scan(ProjectionExpression="PK, SK")
    with ddb_table.batch_writer() as writer:
        for item in scan.get("Items", []):
            writer.delete_item(Key={"PK": item["PK"], "SK": item["SK"]})
    return ddb_table


@pytest.fixture(autouse=True)
def fixed_clock():
    clock.set_now(FIXED_NOW)
    yield FIXED_NOW
    clock.set_now(None)


@pytest.fixture
def bb(table, monkeypatch):
    """moto SQS + Scheduler, and the local solver, wired into the santa config (see tests/backbone.py)."""
    import boto3
    from moto import mock_aws

    from santa import aws, config
    from tests.backbone import GROUP, FakeCognito, FakeSes, LocalSolver

    with mock_aws():
        sqs = boto3.client("sqs", region_name="ap-southeast-2")
        engine_url = sqs.create_queue(QueueName="engine-test.fifo", Attributes={
            "FifoQueue": "true", "ContentBasedDeduplication": "true"})["QueueUrl"]
        failures_url = sqs.create_queue(QueueName="stream-failures-test")["QueueUrl"]
        notify_dlq_url = sqs.create_queue(QueueName="notify-dlq-test")["QueueUrl"]
        notify_dlq_arn = sqs.get_queue_attributes(QueueUrl=notify_dlq_url,
                                                  AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
        notify_url = sqs.create_queue(QueueName="notify-test", Attributes={  # visibility 0: retries are immediate
            "VisibilityTimeout": "0",
            "RedrivePolicy": json.dumps({"deadLetterTargetArn": notify_dlq_arn, "maxReceiveCount": "5"})})["QueueUrl"]
        engine_arn = sqs.get_queue_attributes(QueueUrl=engine_url,
                                              AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
        sch = boto3.client("scheduler", region_name="ap-southeast-2")
        sch.create_schedule_group(Name=GROUP)
        solver = LocalSolver()
        ses = FakeSes()
        monkeypatch.setattr(config, "NOTIFY_QUEUE_URL", notify_url)
        monkeypatch.setattr(config, "SES_SENDER", "Secret Santa <sender@example.com>")
        monkeypatch.setattr(config, "SES_CONFIG_SET", "santa-test")
        monkeypatch.setattr(config, "EMAIL_SANDBOX", False)
        monkeypatch.setattr(config, "EMAIL_REDIRECTS_JSON", "{}")
        monkeypatch.setattr(config, "SEND_INTERVAL_S", 0.0)
        aws.set_client("sesv2", ses)
        cognito = FakeCognito()
        aws.set_client("cognito-idp", cognito)
        monkeypatch.setattr(config, "USER_POOL_ID", "ap-southeast-2_test")
        monkeypatch.setattr(config, "ENGINE_QUEUE_URL", engine_url)
        monkeypatch.setattr(config, "ENGINE_QUEUE_ARN", engine_arn)
        monkeypatch.setattr(config, "STREAM_FAILURES_QUEUE_URL", failures_url)
        monkeypatch.setattr(config, "SCHEDULE_GROUP", GROUP)
        monkeypatch.setattr(config, "SCHEDULER_ROLE_ARN", "arn:aws:iam::123456789012:role/scheduler-test")
        aws.set_client("sqs", sqs)
        aws.set_client("scheduler", sch)
        aws.set_client("lambda", solver)
        try:
            yield SimpleNamespace(sqs=sqs, sch=sch, engine_url=engine_url, failures_url=failures_url,
                                  solver=solver, routed=set(), notify_url=notify_url, notify_dlq_url=notify_dlq_url,
                                  ses=ses, routed_notifs=set(), cognito=cognito)
        finally:
            for name in ("sqs", "scheduler", "lambda", "sesv2", "cognito-idp"):
                aws.set_client(name, None)


@pytest.fixture(autouse=True)
def cursor_key():
    pagination.set_key(b"test-cursor-key-not-a-secret")
    yield
    pagination.set_key(None)


# ---- Lambda helpers ---------------------------------------------------------------
@dataclass
class FakeContext:
    function_name: str = "fn-test"
    memory_limit_in_mb: int = 512
    invoked_function_arn: str = "arn:aws:lambda:ap-southeast-2:000000000000:function:fn-test"
    aws_request_id: str = "req-00000000"


@pytest.fixture
def lambda_context():
    return FakeContext()


def load_function(name: str):
    """Import backend/functions/<name>/app.py under a unique module name."""
    path = BACKEND / "functions" / name / "app.py"
    spec = importlib.util.spec_from_file_location(f"fn_{name}_app", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def claims_for(user_id: str, email: str | None = None, name: str | None = None) -> dict:
    c = {"sub": user_id, "token_use": "id"}
    if email:
        c["email"] = email
    if name:
        c["name"] = name
    return c


def http_event(method: str, path: str, *, body=None, claims: dict | None = None,
               headers: dict | None = None, query: dict | None = None) -> dict:
    """An API Gateway HTTP API (payload v2.0) event, as delivered for the `v1` stage."""
    raw_path = f"/v1{path}"
    event = {
        "version": "2.0",
        "routeKey": f"{method} {path}",
        "rawPath": raw_path,
        "rawQueryString": "&".join(f"{k}={v}" for k, v in (query or {}).items()),
        "headers": {"content-type": "application/json", **(headers or {})},
        "queryStringParameters": query,
        "requestContext": {
            "accountId": "000000000000",
            "apiId": "testapi",
            "domainName": "testapi.execute-api.ap-southeast-2.amazonaws.com",
            "http": {"method": method, "path": raw_path, "protocol": "HTTP/1.1",
                     "sourceIp": "127.0.0.1", "userAgent": "pytest"},
            "requestId": "test-request-id",
            "routeKey": f"{method} {path}",
            "stage": "v1",
            "time": "01/Dec/2026:10:00:00 +0000",
            "timeEpoch": 1796119200000,
        },
        "isBase64Encoded": False,
    }
    if claims is not None:
        event["requestContext"]["authorizer"] = {"jwt": {"claims": claims, "scopes": None}}
    if body is not None:
        event["body"] = body if isinstance(body, str) else json.dumps(body)
    return event


def response_json(resp: dict) -> dict:
    return json.loads(resp["body"]) if resp.get("body") else {}
