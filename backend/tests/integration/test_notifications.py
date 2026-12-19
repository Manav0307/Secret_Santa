"""Phase 6: notifications, emails, reminders and incidents (design §3.1, §3.8, §5.3, §5.4, §11.1)."""

import json
import subprocess
import sys

from santa import config, db, keys, notify
from santa import state_machine as sm
from tests.backbone import (
    GROUP,
    NOTIFIER,
    ROUTER,
    at,
    deliver,
    fire,
    notifications,
    pump,
    schedule_names,
    setup_exchange,
    stream_record,
)
from tests.conftest import BACKEND, FakeContext
from tests.helpers import EXCHANGES, ME, WISHLIST, Api, items, meta

DRAW = Api("api_draw")
INCIDENTS = Api("api_incidents")
REG_CLOSE, PLANNING_DEADLINE = "2026-12-06T10:00:00Z", "2026-12-10T10:00:00Z"
USERS = ("org", "a0", "a1", "a2")


def kinds(uid: str) -> list[str]:
    return [n["kind"] for n in notifications(uid)]


def drawn(bb, n: int = 4) -> dict:
    ex = setup_exchange(bb, active=n)
    at(REG_CLOSE)
    fire(bb, ex["id"], "registration_close")
    assert DRAW.call("POST", f"/exchanges/{ex['id']}/draw", "org")[0] == 202
    pump(bb, ex["id"])
    assert meta(ex["id"])["status"] == sm.DRAW_READY
    return ex


def finalized(bb, n: int = 4) -> dict:
    ex = drawn(bb, n)
    assert DRAW.call("POST", f"/exchanges/{ex['id']}/finalize", "org")[0] == 200
    pump(bb, ex["id"])
    assert meta(ex["id"])["status"] == sm.FINALIZED
    return ex


# ---------------------------------------------------------------- emails
def test_draw_ready_reaches_every_participant_in_app_and_by_email(bb):
    ex = drawn(bb)
    for uid in USERS:
        assert kinds(uid) == ["draw_ready"]
    deliver(bb, USERS)
    assert len(bb.ses.sent) == 4
    for uid in USERS:
        [mail] = bb.ses.to(f"{uid}@example.com")
        assert mail["Content"]["Template"]["TemplateName"] == "santa-test-draw_ready"
        assert mail["ConfigurationSetName"] == "santa-test"
        assert {"Name": "kind", "Value": "draw_ready"} in mail["EmailTags"]
        data = json.loads(mail["Content"]["Template"]["TemplateData"])
        assert data["exchangeName"] == "Office Party" and data["appUrl"].endswith(f"/exchanges/{ex['id']}")
        [note] = notifications(uid)
        assert note["emailStatus"] == "sent" and note["emailAttempts"] == 1


def test_no_email_or_notification_names_anyone(bb):
    ex = setup_exchange(bb, active=4)
    for uid in USERS:  # distinctive names, so a match can't be a coincidence
        assert ME.call("PATCH", "/me", uid, {"displayName": f"Zebedee {uid.upper()} Quill"})[0] == 200
    at(REG_CLOSE)
    fire(bb, ex["id"], "registration_close")
    DRAW.call("POST", f"/exchanges/{ex['id']}/draw", "org")
    pump(bb, ex["id"])
    deliver(bb, USERS)
    assert len(bb.ses.sent) == 4
    names = [p["displayName"] for p in items(ex["id"], "PART#")]
    assert all(n.startswith("Zebedee") for n in names)
    pids = [p["participantId"] for p in items(ex["id"], "PART#")]
    blob = json.dumps(bb.ses.sent) + json.dumps([notifications(u) for u in USERS], default=str)
    assert not any(n in blob for n in names) and not any(p in blob for p in pids)


def test_opt_out_and_bounced_addresses_get_in_app_only(bb):
    ex = setup_exchange(bb, active=4)
    assert ME.call("PATCH", "/me", "a0", {"emailNotifications": False})[0] == 200
    db.table().update_item(Key={"PK": keys.user_pk("a1"), "SK": keys.PROFILE},
                           UpdateExpression="SET emailBounced = :t", ExpressionAttributeValues={":t": True})
    at(REG_CLOSE)
    fire(bb, ex["id"], "registration_close")
    DRAW.call("POST", f"/exchanges/{ex['id']}/draw", "org")
    pump(bb, ex["id"])
    deliver(bb, USERS)
    assert sorted(m["Destination"]["ToAddresses"][0] for m in bb.ses.sent) == ["a2@example.com", "org@example.com"]
    assert notifications("a0")[0]["emailSkipReason"] == "opted_out"
    assert notifications("a1")[0]["emailSkipReason"] == "bounced"
    assert kinds("a0") == kinds("a1") == ["draw_ready"]


def test_ses_bounce_marks_the_profile(bb):
    setup_exchange(bb, active=1)
    event = {"Records": [{"EventSource": "aws:sns", "Sns": {"Message": json.dumps({
        "eventType": "Bounce", "bounce": {"bounceType": "Permanent"}, "mail": {"tags": {"userId": ["org"]}}})}}]}
    NOTIFIER.handler(event, FakeContext())
    assert db.get(keys.user_pk("org"), keys.PROFILE)["emailBounced"] is True
    transient = {"eventType": "Bounce", "bounce": {"bounceType": "Transient"}, "mail": {"tags": {"userId": ["x"]}}}
    assert NOTIFIER.on_ses_event(transient) == "ignored"


def test_in_app_only_kinds_are_never_emailed(bb):
    setup_exchange(bb, active=1)
    notify.send(["org"], "draw_undetermined", meta(items_first_exchange()))
    deliver(bb, ["org"])
    assert bb.ses.sent == [] and notifications("org")[0]["emailSkipReason"] == "in_app_only"


def items_first_exchange() -> str:
    return db.query_prefix(keys.user_pk("org"), "", index="GSI1")[0][0]["GSI1SK"].rsplit("#", 1)[-1]


def test_sandbox_redirects_one_user_and_skips_the_rest(bb, monkeypatch):
    monkeypatch.setattr(config, "EMAIL_SANDBOX", True)
    monkeypatch.setattr(config, "EMAIL_REDIRECTS_JSON", json.dumps({"org@example.com": "me@verified.test"}))
    drawn(bb)
    deliver(bb, USERS)
    assert [m["Destination"]["ToAddresses"] for m in bb.ses.sent] == [["me@verified.test"]]
    assert notifications("org")[0]["emailRedirected"] is True
    assert {notifications(u)[0]["emailSkipReason"] for u in ("a0", "a1", "a2")} == {"sandbox"}


def test_a_temporary_ses_failure_is_retried_without_touching_the_draw(bb):
    ex = drawn(bb)
    before = meta(ex["id"])
    bb.ses.fail = ["TooManyRequestsException", "TooManyRequestsException"]
    deliver(bb, USERS)
    assert len(bb.ses.sent) == 4  # everyone got exactly one email in the end
    assert sum(n["emailAttempts"] for u in USERS for n in notifications(u)) == 6  # 4 sent + 2 retried
    after = meta(ex["id"])
    assert (after["status"], after["version"], after["currentDrawVersion"]) == \
        (before["status"], before["version"], before["currentDrawVersion"])


def test_five_failures_end_in_the_dlq_and_permanent_errors_stop(bb):
    setup_exchange(bb, active=1)
    notify.send(["org"], "draw_ready", meta(items_first_exchange()))
    bb.ses.fail = ["InternalFailure"] * 10
    deliver(bb, ["org"], passes=8)
    dlq = bb.sqs.receive_message(QueueUrl=bb.notify_dlq_url, MaxNumberOfMessages=10).get("Messages", [])
    assert len(dlq) == 1 and json.loads(dlq[0]["Body"])["userId"] == "org"
    assert notifications("org")[0]["emailStatus"] == "retrying"

    make_more = notify.send(["org"], "draw_finalized", meta(items_first_exchange()))
    assert make_more == 1
    bb.ses.fail = ["MessageRejected"]
    deliver(bb, ["org"])
    final = [n for n in notifications("org") if n["kind"] == "draw_finalized"][0]
    assert final["emailStatus"] == "failed" and final["emailError"] == "MessageRejected"


def test_repeat_delivery_and_poison_records(bb):
    drawn(bb)
    deliver(bb, USERS)
    sent = len(bb.ses.sent)
    note = notifications("org")[0]
    NOTIFIER.handler({"Records": [{"messageId": "again", "body": json.dumps({"userId": "org", "sk": note["SK"]})}]},
                     FakeContext())
    assert len(bb.ses.sent) == sent, "a repeat delivery must not email twice"
    bad = {"PK": "USER#org", "SK": "NOTIF#2026#bad"}  # no userId
    good = {**note, "SK": note["SK"]}
    resp = ROUTER.handler({"Records": [stream_record(bad, 1), stream_record(good, 2)]}, FakeContext())
    assert resp == {"batchItemFailures": []}
    assert len(bb.sqs.receive_message(QueueUrl=bb.failures_url).get("Messages", [])) == 1


# ---------------------------------------------------------------- catalogue
def test_finalize_notifies_participants_once_even_if_redelivered(bb):
    ex = finalized(bb)
    for uid in USERS:
        assert kinds(uid).count("draw_finalized") == 1
    evt = [e for e in items(ex["id"], "EVT#") if e["eventType"] == "NOTIFY_ALL"][0]
    bb.routed.discard(evt["SK"])  # the stream delivers it again
    pump(bb, ex["id"])
    from tests.backbone import ENGINE
    ENGINE.handler({"Records": [{"body": json.dumps({"type": "NOTIFY_ALL", "exchangeId": ex["id"],
                                                     "payload": {"kind": "draw_finalized"},
                                                     "dedupId": evt["dedupId"], "createdAt": evt["createdAt"]})}]},
                   FakeContext())
    for uid in USERS:
        assert kinds(uid).count("draw_finalized") == 1


def test_schedule_change_notifies_members_but_not_the_organizer(bb):
    ex = setup_exchange(bb, active=3, joined_only=1)
    version = meta(ex["id"])["version"]
    s, body, _ = EXCHANGES.call("PATCH", f"/exchanges/{ex['id']}", "org", {"budgetMax": 1500},
                                headers={"if-match": f'"{version}"'})
    assert s == 200, body
    pump(bb, ex["id"])
    assert kinds("org") == []
    assert kinds("a0") == kinds("a1") == kinds("j0") == ["schedule_changed"]


def test_cancel_and_dismiss_tell_everyone_not_to_buy(bb):
    ex = drawn(bb)
    assert EXCHANGES.call("POST", f"/exchanges/{ex['id']}/cancel", "org", {})[0] == 200
    pump(bb, ex["id"])
    for uid in USERS:
        assert kinds(uid).count("exchange_cancelled") == 1
    assert "Do not buy" in [n for n in notifications("a0") if n["kind"] == "exchange_cancelled"][0]["body"]

    ex2 = setup_exchange(bb, active=2)  # too few at registration close -> dismissed
    at(meta(ex2["id"])["registrationDeadline"])
    fire(bb, ex2["id"], "registration_close")
    assert meta(ex2["id"])["status"] == sm.DISMISSED
    assert "exchange_dismissed" in kinds("org") and "exchange_dismissed" in kinds("a0")


# ---------------------------------------------------------------- reminders
def test_reminder_schedules_follow_a_date_change(bb):
    ex = setup_exchange(bb, active=1)
    assert {"remind-registration", "remind-draw", "remind-finalize", "remind-exchange"} <= \
        set(schedule_names(bb, ex["id"]))
    s, body, _ = EXCHANGES.call("PATCH", f"/exchanges/{ex['id']}", "org", {"registrationDurationHours": 100},
                                headers={"if-match": '"1"'})
    assert s == 200, body
    pump(bb, ex["id"])
    sched = bb.sch.get_schedule(Name=f"ex-{ex['id']}-remind-registration", GroupName=GROUP)
    assert sched["ScheduleExpression"] == "at(2026-12-04T14:00:00)"  # new deadline - 24 h


def test_registration_reminder_skips_people_who_are_ready(bb):
    ex = setup_exchange(bb, active=3, joined_only=1)
    WISHLIST.call("PUT", f"/exchanges/{ex['id']}/wishlist", "a0", {"note": "books", "items": []})
    at("2026-12-05T10:00:00Z")
    fire(bb, ex["id"], "remind-registration")
    assert kinds("a0") == []                                     # confirmed + wishlist
    assert kinds("a1") == kinds("j0") == ["registration_reminder"]  # empty wishlist / not confirmed
    note = notifications("j0")[0]
    assert "Registration closes on Sun 06 Dec, 15:30 (Asia/Kolkata)" in note["body"]


def test_draw_finalize_and_exchange_reminders_recheck_the_state(bb):
    ex = setup_exchange(bb, active=4)
    at(REG_CLOSE)
    fire(bb, ex["id"], "registration_close")
    at("2026-12-07T04:00:00Z")
    fire(bb, ex["id"], "remind-draw")
    assert kinds("org") == ["draw_reminder"] and kinds("a0") == []
    DRAW.call("POST", f"/exchanges/{ex['id']}/draw", "org")
    pump(bb, ex["id"])
    at("2026-12-09T10:00:00Z")
    fire(bb, ex["id"], "remind-finalize")
    for uid in USERS:
        assert kinds(uid).count("finalize_reminder") == 1
    # remind-exchange only applies once FINALIZED
    from santa import schedules
    from tests.backbone import run_engine
    run_engine([schedules.deadline_message(ex["id"], "remind-exchange", "2026-12-23T12:00:00Z")])
    pump(bb, ex["id"])
    assert "exchange_reminder" not in kinds("a0")
    DRAW.call("POST", f"/exchanges/{ex['id']}/finalize", "org")
    pump(bb, ex["id"])
    at("2026-12-23T12:00:00Z")
    fire(bb, ex["id"], "remind-exchange")
    assert kinds("a0").count("exchange_reminder") == 1


# ---------------------------------------------------------------- in-app endpoints
def test_notification_list_unread_count_and_mark_read(bb):
    ex = setup_exchange(bb, active=1)
    m = meta(ex["id"])
    for i in range(25):
        notify.send(["org"], "draw_ready", m, seed=f"s{i}", created_at=f"2026-12-01T10:{i:02d}:00Z")
    s, page, _ = ME.call("GET", "/me/notifications", "org")
    assert s == 200 and len(page["items"]) == 20 and page["unreadCount"] == 25
    assert page["unreadCountCapped"] is False and page["nextCursor"]
    assert page["items"][0]["createdAt"] == "2026-12-01T10:24:00Z"  # newest first
    s, page2, _ = ME.call("GET", "/me/notifications", "org", query={"cursor": page["nextCursor"]})
    assert s == 200 and len(page2["items"]) == 5 and page2["nextCursor"] is None
    nid = page["items"][0]["notificationId"]
    assert ME.call("POST", f"/me/notifications/{nid}/read", "org", {})[0] == 200
    assert ME.call("POST", f"/me/notifications/{nid}/read", "org", {})[0] == 200  # idempotent
    assert ME.call("GET", "/me/notifications", "org")[1]["unreadCount"] == 24
    from tests.helpers import make_user
    make_user("other")
    assert ME.call("POST", f"/me/notifications/{nid}/read", "other", {})[0] == 404  # not theirs
    assert ME.call("POST", "/me/notifications/garbage/read", "org", {})[0] == 404


# ---------------------------------------------------------------- incidents
def test_incidents_lifecycle_and_privacy(bb):
    ex = drawn(bb)
    path = f"/exchanges/{ex['id']}/incidents"
    report = {"type": "CANT_PARTICIPATE", "description": "I'm ill and can't make it."}
    assert INCIDENTS.call("POST", path, "a0", report)[0] == 409  # only once the draw is final
    DRAW.call("POST", f"/exchanges/{ex['id']}/finalize", "org")
    pump(bb, ex["id"])
    s, inc, _ = INCIDENTS.call("POST", path, "a0", report)
    assert s == 201 and inc["status"] == "open" and "reporter" not in inc
    assert INCIDENTS.call("POST", path, "a1", {"type": "OTHER", "description": "x"})[0] == 201
    assert INCIDENTS.call("POST", path, "a1", {"type": "NOPE", "description": "x"})[0] == 400
    assert kinds("org").count("incident_reported") == 2
    deliver(bb, ["org"])
    assert "incident_reported" in bb.ses.kinds_to("org@example.com")

    mine = INCIDENTS.call("GET", path, "a0")[1]["incidents"]
    assert len(mine) == 1 and mine[0]["description"] == report["description"]
    assert len(INCIDENTS.call("GET", path, "a2")[1]["incidents"]) == 0
    everything = INCIDENTS.call("GET", path, "org")[1]["incidents"]
    assert len(everything) == 2 and all("reporter" in i for i in everything)
    assert INCIDENTS.call("GET", path, "stranger")[0] == 404

    iid = inc["incidentId"]
    assert INCIDENTS.call("PATCH", f"{path}/{iid}", "a0", {"status": "resolved"})[0] == 403
    s, upd, _ = INCIDENTS.call("PATCH", f"{path}/{iid}", "org", {"status": "resolved", "organizerNote": "Noted"})
    assert s == 200 and upd["status"] == "resolved" and upd["organizerNote"] == "Noted"
    assert INCIDENTS.call("PATCH", f"{path}/bogus", "org", {"status": "resolved"})[0] == 404
    assert meta(ex["id"])["status"] == sm.FINALIZED, "an incident never changes the exchange by itself"


# ---------------------------------------------------------------- templates
def test_ses_templates_in_template_yaml_match_the_catalogue():
    script = str(BACKEND / "scripts" / "gen_ses_templates.py")
    out = subprocess.run([sys.executable, script, "--check"], capture_output=True)  # noqa: S603 - our own script
    assert out.returncode == 0, "run: python scripts/gen_ses_templates.py"
    text = (BACKEND / "template.yaml").read_text(encoding="utf-8")
    for kind in notify.EMAIL_KINDS:
        assert f"santa-${{Stage}}-{kind}" in text
    assert len(notify.EMAIL_KINDS) == 13
    for entry in notify.CATALOGUE.values():  # only {when} is ever filled in: no names can leak
        assert entry["body"].replace("{when}", "").count("{") == 0
