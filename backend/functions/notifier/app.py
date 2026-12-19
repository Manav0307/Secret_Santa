"""fn-notifier: emails in-app notifications through SES, and records bounces (design §5.3, §11.1).

Triggers
* notify queue (SQS standard, batch 10, ReportBatchItemFailures): {"userId", "sk"} per NOTIF# item.
* SES bounce/complaint SNS topic: marks the profile `emailBounced = true` (in-app only from then on).

Per notification: skip email (status `skipped`, with a reason) for in-app-only kinds, users who
turned email off, bounced addresses and, in the dev sandbox, unverified addresses; otherwise send
the kind's SES template. A temporary SES error is retried by SQS (after 5 receives: notify-dlq);
a permanent one marks the notification `failed`. Nothing here touches exchanges or draws.

Privacy: logs carry kinds and statuses only, never addresses, titles or bodies.
"""

import json
import time

from aws_lambda_powertools import Tracer
from botocore.exceptions import ClientError

from santa import aws, clock, config, db, keys, metrics, notify
from santa.log import get_logger

logger = get_logger()
tracer = Tracer()
metrics_ = metrics.get_metrics()

PERMANENT = {"MessageRejected", "MailFromDomainNotVerifiedException", "NotFoundException", "BadRequestException"}
SIMULATOR_DOMAIN = "@simulator.amazonses.com"
_last_send = 0.0


def _redirects() -> dict[str, str]:
    try:
        raw = json.loads(config.EMAIL_REDIRECTS_JSON or "{}")
    except ValueError:
        return {}
    return {str(k).lower(): str(v) for k, v in raw.items()} if isinstance(raw, dict) else {}


def _destination(email: str) -> tuple[str | None, str | None]:
    """(address to send to, or None) and the skip reason."""
    redirects = _redirects()
    dest = redirects.get(email.lower(), email)
    if config.EMAIL_SANDBOX and dest not in redirects.values() and not dest.lower().endswith(SIMULATOR_DOMAIN):
        return None, "sandbox"
    return dest, None


def _mark(pk: str, sk: str, status: str, **extra) -> None:
    sets = {"emailStatus": status, "emailUpdatedAt": clock.now_iso(), **extra}
    names = {f"#a{i}": k for i, k in enumerate(sets)}
    values = {f":a{i}": v for i, v in enumerate(sets.values())}
    db.table().update_item(Key={"PK": pk, "SK": sk},
                           UpdateExpression="SET " + ", ".join(f"#a{i} = :a{i}" for i in range(len(sets))),
                           ConditionExpression="attribute_exists(PK)", ExpressionAttributeNames=names,
                           ExpressionAttributeValues=values)


def _throttle() -> None:
    """Stay under the SES sending rate (sandbox: 1/s; two instances at most -> 2 s apart each)."""
    global _last_send
    wait = config.SEND_INTERVAL_S - (time.monotonic() - _last_send)
    if wait > 0:
        time.sleep(wait)
    _last_send = time.monotonic()


def deliver(msg: dict) -> str:
    """Process one notification. Returns the email status; raises to have SQS retry it."""
    user_id, sk = msg["userId"], msg["sk"]
    pk = keys.user_pk(user_id)
    item = db.get(pk, sk, consistent=True)
    if not item:
        return "gone"
    if item.get("emailStatus") in ("sent", "skipped", "failed"):
        return item["emailStatus"]  # a repeat delivery: already handled
    kind = item.get("kind")
    if kind not in notify.EMAIL_KINDS:
        _mark(pk, sk, "skipped", emailSkipReason="in_app_only")
        return "skipped"
    profile = db.get(pk, keys.PROFILE, consistent=True) or {}
    reason = None
    if not profile.get("email"):
        reason = "no_email"
    elif profile.get("emailNotifications") is False:
        reason = "opted_out"
    elif profile.get("emailBounced"):
        reason = "bounced"
    dest = None
    if not reason:
        dest, reason = _destination(profile["email"])
    if reason:
        _mark(pk, sk, "skipped", emailSkipReason=reason)
        metrics.count("EmailsSkipped")
        return "skipped"

    data = item.get("data") or {}
    exchange_id = data.get("exchangeId") or item.get("exchangeId")
    link = f"{config.APP_BASE_URL.rstrip('/')}/exchanges/{exchange_id}" if exchange_id else config.APP_BASE_URL
    template_data = {"exchangeName": data.get("exchangeName") or "your exchange",
                     "when": data.get("when") or "", "appUrl": link}
    attempts = int(item.get("emailAttempts") or 0) + 1
    _throttle()
    try:
        resp = aws.client("sesv2").send_email(
            FromEmailAddress=config.SES_SENDER,
            Destination={"ToAddresses": [dest]},
            Content={"Template": {"TemplateName": notify.template_name(kind),
                                  "TemplateData": json.dumps(template_data)}},
            ConfigurationSetName=config.SES_CONFIG_SET,
            EmailTags=[{"Name": "kind", "Value": kind}, {"Name": "userId", "Value": user_id}],
        )
    except ClientError as exc:
        code = exc.response["Error"]["Code"]
        if code in PERMANENT:
            _mark(pk, sk, "failed", emailAttempts=attempts, emailError=code)
            metrics.count("EmailsFailed")
            logger.warning("email failed permanently", extra={"kind": kind, "code": code})
            return "failed"
        _mark(pk, sk, "retrying", emailAttempts=attempts, emailError=code)
        logger.warning("email failed; SQS will retry", extra={"kind": kind, "code": code})
        raise
    _mark(pk, sk, "sent", emailAttempts=attempts, emailSentAt=clock.now_iso(), sesMessageId=resp.get("MessageId"),
          emailRedirected=dest.lower() != profile["email"].lower())
    metrics.count("NotificationsSent")
    logger.info("email sent", extra={"kind": kind})
    return "sent"


def on_ses_event(message: dict) -> str:
    """SES configuration-set event via SNS: permanent bounce or complaint -> stop emailing that user."""
    event_type = message.get("eventType") or message.get("notificationType")
    if event_type == "Bounce" and (message.get("bounce") or {}).get("bounceType") != "Permanent":
        return "ignored"  # transient: SES retries those itself
    if event_type not in ("Bounce", "Complaint"):
        return "ignored"
    user_ids = ((message.get("mail") or {}).get("tags") or {}).get("userId") or []
    for uid in user_ids[:1]:
        try:
            db.table().update_item(
                Key={"PK": keys.user_pk(uid), "SK": keys.PROFILE},
                UpdateExpression="SET emailBounced = :t, emailBouncedAt = :now, emailBounceType = :ty",
                ConditionExpression="attribute_exists(PK)",
                ExpressionAttributeValues={":t": True, ":now": clock.now_iso(), ":ty": event_type})
        except ClientError as exc:
            if not db.is_conditional_failure(exc):
                raise
            return "unknown_user"
        metrics.count("EmailsBounced")
        logger.warning("address marked as bounced", extra={"eventType": event_type})
        return "marked"
    return "no_user_tag"


@metrics_.log_metrics
@logger.inject_lambda_context(clear_state=True)
@tracer.capture_lambda_handler
def handler(event, context):
    records = event.get("Records", [])
    if records and records[0].get("EventSource") == "aws:sns":
        for r in records:
            try:
                on_ses_event(json.loads(r["Sns"]["Message"]))
            except (KeyError, ValueError):
                logger.error("malformed SES event; ignored")
        return {}
    failures = []
    for r in records:
        try:
            deliver(json.loads(r["body"]))
        except (KeyError, ValueError):
            logger.error("malformed notify message; dropped")
        except ClientError as exc:  # code only: SES messages can contain addresses
            logger.error("notification delivery failed; will retry", extra={"code": exc.response["Error"]["Code"]})
            failures.append({"itemIdentifier": r["messageId"]})
        except Exception:
            logger.exception("notification delivery failed; will retry")
            failures.append({"itemIdentifier": r["messageId"]})
    return {"batchItemFailures": failures}
