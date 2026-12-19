"""User profile items (`USER#<sub> / PROFILE`, design §7.2)."""

from botocore.exceptions import ClientError

from santa import clock, db, keys
from santa.errors import Forbidden, NotFound

MAX_DISPLAY_NAME = 50


def default_display_name(email: str | None, name: str | None) -> str:
    if name and name.strip():
        return name.strip()[:MAX_DISPLAY_NAME]
    if email and "@" in email:
        return email.split("@", 1)[0][:MAX_DISPLAY_NAME] or "Santa"
    return "Santa"


def new_profile_item(user_id: str, email: str | None, name: str | None = None) -> dict:
    now = clock.now_iso()
    return {
        "PK": keys.user_pk(user_id),
        "SK": keys.PROFILE,
        "type": "USER",
        "userId": user_id,
        "email": (email or "").lower(),
        "displayName": default_display_name(email, name),
        "timezone": "UTC",
        "emailNotifications": True,
        "emailBounced": False,
        "organizedActive": 0,
        "participatingActive": 0,
        "createdAt": now,
        "updatedAt": now,
    }


def ensure_profile(user_id: str, claims: dict) -> dict:
    """Read my profile; if the sign-up trigger never ran, create it from the token claims.

    A deleted account leaves a short-lived tombstone (deletedAt), so a token that is still valid
    for up to an hour after deletion can't quietly create a new profile. While a deletion is
    pending, nothing new can start either (it would block the deletion).
    """
    item = db.get(keys.user_pk(user_id), keys.PROFILE)
    if item and item.get("deletedAt"):
        raise Forbidden("This account has been deleted.")
    if item and item.get("deletionRequestedAt"):
        raise Forbidden("This account is being deleted.")
    if item:
        return item
    if not claims.get("email"):
        raise NotFound("Profile not found.")
    item = new_profile_item(user_id, claims.get("email"), claims.get("name"))
    try:
        db.table().put_item(Item=item, ConditionExpression="attribute_not_exists(PK)")
    except ClientError as exc:
        if not db.is_conditional_failure(exc):
            raise
        item = db.get(keys.user_pk(user_id), keys.PROFILE)
    return item
