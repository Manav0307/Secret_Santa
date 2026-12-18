"""User profile items (`USER#<sub> / PROFILE`, design §7.2)."""

from santa import clock, keys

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
