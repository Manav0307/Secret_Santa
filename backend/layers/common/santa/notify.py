"""Notification catalogue and writers (design §5.3, §11.1; Phase 6 §6.4).

One entry per kind: the in-app title/body and, for kinds that are emailed, the email subject and
text. `scripts/gen_ses_templates.py` turns the email parts into the SES templates in
template.yaml (a test keeps them in sync), so the wording lives in exactly one place.

Placeholders: {when} (a date in the exchange's time zone). Emails also get {exchangeName} and a
link to the exchange. No text ever names a participant or a recipient.
"""

import hashlib
from datetime import datetime
from zoneinfo import ZoneInfo

from santa import clock, config, db, events

CATALOGUE: dict[str, dict] = {
    "draw_ready": {
        "title": "Your Secret Santa assignment is ready",
        "body": "Open the app to see who you're buying for.",
        "subject": "Your Secret Santa assignment is ready",
    },
    "assignment_changed": {
        "title": "Your Secret Santa assignment changed",
        "body": "Someone left the exchange, so your assignment was updated. Open the app to see it.",
        "subject": "Your Secret Santa assignment changed",
    },
    "consent_requested": {
        "title": "Your answer is needed for the draw",
        "body": ("Your current restrictions are part of a set of constraints preventing a valid draw. "
                 "Please review the proposed change and choose whether you agree."),
        "subject": "Your answer is needed for the Secret Santa draw",
    },
    "consent_reminder": {
        "title": "Reminder: your answer is needed",
        "body": "Your answer is needed to complete the draw. Please respond by {when}.",
        "subject": "Reminder: your answer is needed for the draw",
    },
    "registration_reminder": {
        "title": "Registration closes soon",
        "body": "Registration closes {when}. Confirm your place and add your wishlist before then.",
        "subject": "Secret Santa registration closes soon",
    },
    "draw_reminder": {
        "title": "Time to start the draw",
        "body": "Start the draw, or it will start automatically {when}.",
        "subject": "Start your Secret Santa draw",
    },
    "finalize_reminder": {
        "title": "Assignments lock soon",
        "body": "Assignments lock {when}. Withdraw before then if you can't take part.",
        "subject": "Secret Santa assignments lock soon",
    },
    "schedule_changed": {
        "title": "The exchange details changed",
        "body": "The organizer updated the dates or the budget. Open the app to see the details.",
        "subject": "Your Secret Santa exchange details changed",
    },
    "draw_finalized": {
        "title": "Assignments are final",
        "body": "The draw is locked. You can now buy your gift.",
        "subject": "Secret Santa assignments are final",
    },
    "exchange_reminder": {
        "title": "Gift exchange coming up",
        "body": "The gift exchange is {when}. Don't forget your gift!",
        "subject": "Your Secret Santa gift exchange is coming up",
    },
    "exchange_dismissed": {
        "title": "Exchange dismissed",
        "body": "This exchange ended without a valid draw. Do not buy or send gifts.",
        "subject": "Secret Santa exchange dismissed: do not buy or send gifts",
    },
    "exchange_cancelled": {
        "title": "Exchange cancelled",
        "body": "The organizer cancelled this exchange. Do not buy or send gifts.",
        "subject": "Secret Santa exchange cancelled: do not buy or send gifts",
    },
    "incident_reported": {
        "title": "A participant reported an issue",
        "body": "Open the app to review the report.",
        "subject": "A Secret Santa participant reported an issue",
    },
    # in-app only (no "subject": never emailed)
    "draw_undetermined": {
        "title": "The draw needs more time",
        "body": ("We couldn't yet work out whether a valid draw is possible. "
                 "The planning deadline still applies."),
    },
    "resolution_out_of_time": {
        "title": "The draw can't be completed in time",
        "body": ("There isn't enough time before the planning deadline to ask for the changes a valid "
                 "draw needs. The exchange will be dismissed at the deadline."),
    },
}

EMAIL_KINDS = tuple(k for k, v in CATALOGUE.items() if "subject" in v)


def template_name(kind: str, stage: str | None = None) -> str:
    return f"santa-{stage or config.STAGE}-{kind}"


def format_when(iso: str, tz: str | None) -> str:
    """'on Fri 25 Dec, 17:30 (Asia/Kolkata)': a date in the exchange's own time zone."""
    try:
        zone = ZoneInfo(tz or "UTC")
    except Exception:  # noqa: BLE001 - an unknown zone falls back to UTC
        zone, tz = ZoneInfo("UTC"), "UTC"
    local: datetime = clock.parse(iso).astimezone(zone)
    return f"on {local:%a %d %b, %H:%M} ({tz or 'UTC'})"


def seeded_id(seed: str, user_id: str) -> str:
    return hashlib.sha256(f"{seed}|{user_id}".encode()).hexdigest()[:32].upper()


def build(user_id: str, kind: str, meta: dict | None, *, when: str | None = None,
          seed: str | None = None, created_at: str | None = None) -> dict:
    entry = CATALOGUE[kind]
    when_text = format_when(when, (meta or {}).get("timezone")) if when else ""
    data = {}
    if meta:
        data = {"exchangeId": meta["exchangeId"], "exchangeName": meta.get("name", "")}
    if when:
        data["when"] = when_text
    return events.notification(
        user_id, kind, entry["title"], entry["body"].format(when=when_text),
        exchange_id=meta["exchangeId"] if meta else None, data=data,
        notif_id=seeded_id(seed, user_id) if seed else None, created_at=created_at if seed else None)


def send(user_ids, kind: str, meta: dict | None, *, when: str | None = None,
         seed: str | None = None, created_at: str | None = None) -> int:
    """Write one notification per user. With a seed it's safe to repeat: existing ones are kept."""
    items = [build(u, kind, meta, when=when, seed=seed, created_at=created_at)
             for u in dict.fromkeys(u for u in user_ids if u)]
    if not items:
        return 0
    if seed:  # only write the missing ones, so a redelivered message never emails twice
        found = db.batch_get([(i["PK"], i["SK"]) for i in items])
        items = [i for i in items if (i["PK"], i["SK"]) not in found]
    db.batch_write(puts=items)
    return len(items)
