"""fn-stream-router: forwards outbox `EVT#` inserts from the table stream to the engine queue (design §1, §2).

The event source mapping filters to INSERTs whose SK starts with `EVT#` (correction C8), so no
other item (and never an assignment) reaches this code. Each event becomes one FIFO message
with MessageGroupId = exchangeId (or userId) and MessageDeduplicationId = dedupId.

A record that can never be delivered (malformed event) is parked in the stream-failures queue
and acknowledged, so it can't block the records after it. A temporary failure (SQS error) is
reported as a batch item failure; Lambda retries from that record (bisecting the batch), and
after 5 retries the stream sends the batch metadata to stream-failures as well.
"""

import json

from aws_lambda_powertools import Tracer
from boto3.dynamodb.types import TypeDeserializer

from santa import aws, config, db
from santa.log import get_logger

logger = get_logger()
tracer = Tracer()
_deser = TypeDeserializer()


class Malformed(Exception):
    pass


def to_message(image: dict) -> tuple[dict, str, str]:
    """(message body, group id, dedup id) for one EVT# item, or raise Malformed."""
    item = db.from_dynamo({k: _deser.deserialize(v) for k, v in image.items()})
    if not str(item.get("SK", "")).startswith("EVT#"):
        raise Malformed("not an event item")
    event_type, group, dedup = item.get("eventType"), item.get("groupId"), item.get("dedupId")
    if not (isinstance(event_type, str) and event_type and isinstance(group, str) and group
            and isinstance(dedup, str) and 0 < len(dedup) <= 128):
        raise Malformed("event is missing eventType, groupId or dedupId")
    body = {
        "type": event_type,
        "payload": item.get("payload") or {},
        "correlationId": item.get("correlationId") or dedup,
        "dedupId": dedup,
    }
    if item.get("exchangeId"):
        body["exchangeId"] = item["exchangeId"]
    if item.get("userId"):
        body["userId"] = item["userId"]
    return body, group, dedup


def park(record: dict, reason: str) -> None:
    """Send an undeliverable record to stream-failures (keys and reason only, no item contents)."""
    ddb = record.get("dynamodb", {})
    aws.sqs().send_message(QueueUrl=config.STREAM_FAILURES_QUEUE_URL, MessageBody=json.dumps({
        "source": "fn-stream-router", "reason": reason, "eventID": record.get("eventID"),
        "keys": ddb.get("Keys"), "sequenceNumber": ddb.get("SequenceNumber"),
    }))


@logger.inject_lambda_context(clear_state=True)
@tracer.capture_lambda_handler
def handler(event, context):
    failures = []
    forwarded = parked = 0
    for record in event.get("Records", []):
        seq = record.get("dynamodb", {}).get("SequenceNumber")
        try:
            try:
                body, group, dedup = to_message(record["dynamodb"]["NewImage"])
            except (Malformed, KeyError, TypeError, ValueError) as exc:
                logger.error("malformed event parked in stream-failures", extra={"reason": str(exc)})
                park(record, str(exc))
                parked += 1
                continue
            aws.sqs().send_message(QueueUrl=config.ENGINE_QUEUE_URL, MessageBody=json.dumps(body),
                                   MessageGroupId=group, MessageDeduplicationId=dedup)
            logger.info("event forwarded", extra={"messageType": body["type"], "exchangeId": body.get("exchangeId"),
                                                  "correlationId": body["correlationId"]})
            forwarded += 1
        except Exception:
            logger.exception("forwarding failed; will retry from this record")
            failures.append({"itemIdentifier": seq})
            break  # stream order: everything after this record is retried too
    logger.info("batch done", extra={"forwarded": forwarded, "parked": parked, "failed": len(failures)})
    return {"batchItemFailures": failures}
