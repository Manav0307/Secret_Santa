"""Thin DynamoDB wrapper (design §2, shared layer).

Transaction items are built with `put`, `update`, `delete` and `condition_check`. Each can carry
an `on_fail` that says which domain error to raise if *its* condition fails: either an exception
instance, or a callable that receives the item's current value (or None) and returns one.
"""

import random
import time
from collections.abc import Callable, Iterable
from decimal import Decimal
from typing import Any

import boto3
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.config import Config
from botocore.exceptions import ClientError

from santa import config
from santa.errors import AlreadyExists, SantaError

_serializer = TypeSerializer()
_deserializer = TypeDeserializer()
_boto_cfg = Config(retries={"mode": "standard", "max_attempts": 5})
_resource = None
_client = None

OnFail = SantaError | Callable[[dict | None], SantaError] | None


def resource():
    global _resource
    if _resource is None:
        _resource = boto3.resource("dynamodb", endpoint_url=config.DYNAMODB_ENDPOINT, config=_boto_cfg)
    return _resource


def client():
    global _client
    if _client is None:
        _client = boto3.client("dynamodb", endpoint_url=config.DYNAMODB_ENDPOINT, config=_boto_cfg)
    return _client


def table():
    return resource().Table(config.TABLE_NAME)


# ---- value conversion ---------------------------------------------------------
def to_dynamo(value: Any) -> Any:
    """Convert floats to Decimal (DynamoDB rejects floats), recursively."""
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: to_dynamo(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_dynamo(v) for v in value]
    return value


def from_dynamo(value: Any) -> Any:
    """Convert Decimal back to int/float, recursively (for JSON responses)."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: from_dynamo(v) for k, v in value.items()}
    if isinstance(value, (list, set, tuple)):
        return [from_dynamo(v) for v in value]
    return value


def _ser(item: dict) -> dict:
    return {k: _serializer.serialize(to_dynamo(v)) for k, v in item.items()}


def _deser(item: dict | None) -> dict | None:
    if not item:
        return None
    return {k: _deserializer.deserialize(v) for k, v in item.items()}


# ---- single-item reads ----------------------------------------------------------
def get(pk: str, sk: str, consistent: bool = True) -> dict | None:
    return table().get_item(Key={"PK": pk, "SK": sk}, ConsistentRead=consistent).get("Item")


def query_prefix(
    pk: str,
    sk_prefix: str = "",
    *,
    index: str | None = None,
    limit: int | None = None,
    forward: bool = True,
    start_key: dict | None = None,
    consistent: bool = False,
) -> tuple[list[dict], dict | None]:
    """Query one partition, optionally by SK prefix. Returns (items, LastEvaluatedKey)."""
    pk_name, sk_name = ("PK", "SK") if index is None else (f"{index}PK", f"{index}SK")
    expr = "#pk = :pk"
    names = {"#pk": pk_name}
    values: dict[str, Any] = {":pk": pk}
    if sk_prefix:
        expr += " AND begins_with(#sk, :sk)"
        names["#sk"] = sk_name
        values[":sk"] = sk_prefix
    kwargs: dict[str, Any] = {
        "KeyConditionExpression": expr,
        "ExpressionAttributeNames": names,
        "ExpressionAttributeValues": values,
        "ScanIndexForward": forward,
    }
    if index:
        kwargs["IndexName"] = index
    elif consistent:
        kwargs["ConsistentRead"] = True
    if limit:
        kwargs["Limit"] = limit
    if start_key:
        kwargs["ExclusiveStartKey"] = start_key
    resp = table().query(**kwargs)
    return resp.get("Items", []), resp.get("LastEvaluatedKey")


def batch_get(keys: Iterable[tuple[str, str]], consistent: bool = True) -> dict[tuple[str, str], dict]:
    """Get many items. Returns {(PK, SK): item} for the items that exist."""
    keys = list(dict.fromkeys(keys))
    found: dict[tuple[str, str], dict] = {}
    for i in range(0, len(keys), 100):
        pending = {
            config.TABLE_NAME: {
                "Keys": [{"PK": pk, "SK": sk} for pk, sk in keys[i : i + 100]],
                "ConsistentRead": consistent,
            }
        }
        for attempt in range(6):
            resp = resource().batch_get_item(RequestItems=pending)
            for item in resp.get("Responses", {}).get(config.TABLE_NAME, []):
                found[(item["PK"], item["SK"])] = item
            pending = resp.get("UnprocessedKeys") or {}
            if not pending:
                break
            time.sleep(min(0.05 * 2**attempt, 1.0))
        if pending:
            raise RuntimeError("batch_get: unprocessed keys after retries")
    return found


def batch_write(puts: Iterable[dict] = (), deletes: Iterable[tuple[str, str]] = ()) -> None:
    """Unconditional puts/deletes in chunks of 25 (retries unprocessed items)."""
    with table().batch_writer() as writer:
        for item in puts:
            writer.put_item(Item=to_dynamo(item))
        for pk, sk in deletes:
            writer.delete_item(Key={"PK": pk, "SK": sk})


# ---- transaction item builders --------------------------------------------------------
def _expr(op: dict, condition: str | None, names: dict | None, values: dict | None) -> dict:
    if condition:
        op["ConditionExpression"] = condition
    if names:
        op["ExpressionAttributeNames"] = names
    if values:
        op["ExpressionAttributeValues"] = _ser(values)
    return op


def put(item: dict, condition: str | None = None, names: dict | None = None,
        values: dict | None = None, on_fail: OnFail = None) -> dict:
    op = _expr({"TableName": config.TABLE_NAME, "Item": _ser(item)}, condition, names, values)
    return {"Put": op, "_on_fail": on_fail}


def update(pk: str, sk: str, update_expr: str, condition: str | None = None, names: dict | None = None,
           values: dict | None = None, on_fail: OnFail = None) -> dict:
    op = {"TableName": config.TABLE_NAME, "Key": _ser({"PK": pk, "SK": sk}), "UpdateExpression": update_expr}
    return {"Update": _expr(op, condition, names, values), "_on_fail": on_fail}


def delete(pk: str, sk: str, condition: str | None = None, names: dict | None = None,
           values: dict | None = None, on_fail: OnFail = None) -> dict:
    op = {"TableName": config.TABLE_NAME, "Key": _ser({"PK": pk, "SK": sk})}
    return {"Delete": _expr(op, condition, names, values), "_on_fail": on_fail}


def condition_check(pk: str, sk: str, condition: str, names: dict | None = None,
                    values: dict | None = None, on_fail: OnFail = None) -> dict:
    op = {"TableName": config.TABLE_NAME, "Key": _ser({"PK": pk, "SK": sk})}
    return {"ConditionCheck": _expr(op, condition, names, values), "_on_fail": on_fail}


# ---- transactions -----------------------------------------------------------------
def transact(items: list[dict], client_token: str | None = None, max_conflict_retries: int = 3) -> None:
    """Run TransactWriteItems (max 100 items) and translate failures into domain errors."""
    if not items:
        return
    if len(items) > 100:
        raise ValueError("a transaction can hold at most 100 items")
    wire = []
    for it in items:
        (op_name, op), = ((k, v) for k, v in it.items() if k != "_on_fail")
        op = dict(op)
        if op_name != "Put" or "ConditionExpression" in op:
            op["ReturnValuesOnConditionCheckFailure"] = "ALL_OLD"
        wire.append({op_name: op})
    kwargs: dict[str, Any] = {"TransactItems": wire}
    if client_token:
        kwargs["ClientRequestToken"] = client_token

    for attempt in range(max_conflict_retries + 1):
        try:
            client().transact_write_items(**kwargs)
            return
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "TransactionCanceledException":
                raise
            reasons = exc.response.get("CancellationReasons") or []
            for idx, reason in enumerate(reasons):
                if reason.get("Code") == "ConditionalCheckFailed":
                    raise _domain_error(items[idx].get("_on_fail"), _deser(reason.get("Item"))) from None
            if any(r.get("Code") == "TransactionConflict" for r in reasons) and attempt < max_conflict_retries:
                time.sleep(random.uniform(0.02, 0.1) * 2**attempt)  # noqa: S311 (jitter, not crypto)
                continue
            raise


def _domain_error(on_fail: OnFail, old_item: dict | None) -> SantaError:
    if on_fail is None:
        return AlreadyExists()
    if isinstance(on_fail, SantaError):
        return on_fail
    return on_fail(old_item)


def is_conditional_failure(exc: Exception) -> bool:
    return isinstance(exc, ClientError) and exc.response["Error"]["Code"] == "ConditionalCheckFailedException"
