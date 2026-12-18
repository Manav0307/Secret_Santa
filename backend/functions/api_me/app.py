"""fn-api-me: health check and my profile (design §3.1).

Phase 1 routes: GET /health, GET /me, PATCH /me (profile fields only).
Later phases add /me/exchanges, notifications, display-name propagation and DELETE /me.
"""

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from aws_lambda_powertools import Tracer
from aws_lambda_powertools.logging import correlation_paths
from botocore.exceptions import ClientError
from pydantic import Field, field_validator, model_validator

from santa import api, auth, clock, config, db, keys, profiles
from santa.errors import NotFound
from santa.log import get_logger
from santa.models import StrictModel

logger = get_logger()
tracer = Tracer()
app = api.create_app()
_VALID_ZONES = available_timezones()


class PatchMe(StrictModel):
    displayName: str | None = Field(default=None, min_length=1, max_length=profiles.MAX_DISPLAY_NAME)
    timezone: str | None = Field(default=None, max_length=64)
    emailNotifications: bool | None = None

    @field_validator("timezone")
    @classmethod
    def _valid_zone(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if value not in _VALID_ZONES:
            raise ValueError("must be a valid IANA time zone, e.g. Asia/Kolkata")
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("must be a valid IANA time zone, e.g. Asia/Kolkata") from None
        return value

    @model_validator(mode="after")
    def _not_empty(self):
        if self.displayName is None and self.timezone is None and self.emailNotifications is None:
            raise ValueError("provide at least one of displayName, timezone, emailNotifications")
        return self


def _profile_view(item: dict) -> dict:
    return {
        "userId": item["userId"],
        "email": item.get("email"),
        "displayName": item["displayName"],
        "timezone": item.get("timezone", "UTC"),
        "emailNotifications": item.get("emailNotifications", True),
        "limits": {
            "organizedActive": item.get("organizedActive", 0),
            "organizedMax": config.MAX_ORGANIZED_ACTIVE,
            "participatingActive": item.get("participatingActive", 0),
            "participatingMax": config.MAX_PARTICIPATING_ACTIVE,
        },
        "createdAt": item.get("createdAt"),
        "updatedAt": item.get("updatedAt"),
    }


def _load_or_create_profile(uid: str) -> dict:
    """Read my profile; if the sign-up trigger never ran, create it from the token claims."""
    item = db.get(keys.user_pk(uid), keys.PROFILE)
    if item:
        return item
    c = auth.claims(app.current_event)
    if not c.get("email"):
        raise NotFound("Profile not found.")
    item = profiles.new_profile_item(uid, c.get("email"), c.get("name"))
    try:
        db.table().put_item(Item=item, ConditionExpression="attribute_not_exists(PK)")
        logger.info("profile created on first request", extra={"userId": uid})
    except ClientError as exc:
        if not db.is_conditional_failure(exc):
            raise
        item = db.get(keys.user_pk(uid), keys.PROFILE)
    return item


@app.get("/health")
def health():
    return {"status": "ok", "stage": config.STAGE}


@app.get("/me")
def get_me():
    uid = auth.user_id(app.current_event)
    logger.append_keys(userId=uid)
    return _profile_view(_load_or_create_profile(uid))


@app.patch("/me")
def patch_me():
    uid = auth.user_id(app.current_event)
    logger.append_keys(userId=uid)
    body = api.parse_body(app, PatchMe)
    _load_or_create_profile(uid)

    changes = body.model_dump(exclude_none=True)
    changes["updatedAt"] = clock.now_iso()
    names = {f"#f{i}": k for i, k in enumerate(changes)}
    values = {f":v{i}": v for i, v in enumerate(changes.values())}
    expr = "SET " + ", ".join(f"#f{i} = :v{i}" for i in range(len(changes)))
    resp = db.table().update_item(
        Key={"PK": keys.user_pk(uid), "SK": keys.PROFILE},
        UpdateExpression=expr,
        ConditionExpression="attribute_exists(PK)",
        ExpressionAttributeNames=names,
        ExpressionAttributeValues=values,
        ReturnValues="ALL_NEW",
    )
    logger.info("profile updated", extra={"fields": sorted(k for k in changes if k != "updatedAt")})
    return _profile_view(resp["Attributes"])


@logger.inject_lambda_context(correlation_id_path=correlation_paths.API_GATEWAY_HTTP)
@tracer.capture_lambda_handler
def handler(event, context):
    return app.resolve(event, context)
