import pytest

from santa import db, keys
from tests.conftest import claims_for, http_event, load_function, response_json

pytestmark = pytest.mark.integration

auth_sync = load_function("auth_sync")
api_me = load_function("api_me")


def confirm_event(sub="user-1", email="Alice@Example.com", name=None, trigger="PostConfirmation_ConfirmSignUp"):
    attrs = {"sub": sub, "email": email, "email_verified": "true"}
    if name:
        attrs["name"] = name
    return {"version": "1", "triggerSource": trigger, "region": "ap-southeast-2",
            "userPoolId": "pool", "userName": sub, "request": {"userAttributes": attrs}, "response": {}}


# ---- fn-auth-sync -------------------------------------------------------------------
def test_auth_sync_creates_profile_once(table, lambda_context):
    event = confirm_event()
    assert auth_sync.handler(event, lambda_context) == event
    item = db.get(keys.user_pk("user-1"), keys.PROFILE)
    assert item["email"] == "alice@example.com"
    assert item["displayName"] == "Alice"
    assert item["timezone"] == "UTC"
    assert item["organizedActive"] == 0 and item["participatingActive"] == 0

    # Cognito retry / second confirmation: no error, profile unchanged
    table.update_item(Key={"PK": "USER#user-1", "SK": "PROFILE"},
                      UpdateExpression="SET displayName = :n", ExpressionAttributeValues={":n": "Changed"})
    assert auth_sync.handler(confirm_event(name="Other"), lambda_context)
    assert db.get(keys.user_pk("user-1"), keys.PROFILE)["displayName"] == "Changed"


def test_auth_sync_uses_name_attribute(table, lambda_context):
    auth_sync.handler(confirm_event(sub="user-2", name="  Bob Builder "), lambda_context)
    assert db.get(keys.user_pk("user-2"), keys.PROFILE)["displayName"] == "Bob Builder"


def test_auth_sync_ignores_forgot_password(table, lambda_context):
    auth_sync.handler(confirm_event(sub="user-3", trigger="PostConfirmation_ConfirmForgotPassword"), lambda_context)
    assert db.get(keys.user_pk("user-3"), keys.PROFILE) is None


# ---- fn-api-me ----------------------------------------------------------------------
def call(event, ctx):
    resp = api_me.handler(event, ctx)
    return resp["statusCode"], response_json(resp)


def test_health_needs_no_auth(table, lambda_context):
    status, body = call(http_event("GET", "/health"), lambda_context)
    assert status == 200 and body == {"status": "ok", "stage": "test"}


def test_get_me_without_claims_is_401(table, lambda_context):
    status, body = call(http_event("GET", "/me"), lambda_context)
    assert status == 401 and body["error"]["code"] == "UNAUTHENTICATED"


def test_get_me_returns_profile(table, lambda_context):
    auth_sync.handler(confirm_event(sub="u-me"), lambda_context)
    status, body = call(http_event("GET", "/me", claims=claims_for("u-me")), lambda_context)
    assert status == 200
    assert body["userId"] == "u-me"
    assert body["limits"] == {"organizedActive": 0, "organizedMax": 10,
                              "participatingActive": 0, "participatingMax": 25}


def test_get_me_creates_missing_profile_from_token(table, lambda_context):
    status, body = call(http_event("GET", "/me", claims=claims_for("u-new", email="carol@example.com")),
                        lambda_context)
    assert status == 200 and body["displayName"] == "carol"
    assert db.get(keys.user_pk("u-new"), keys.PROFILE) is not None


def test_get_me_without_profile_or_email_is_404(table, lambda_context):
    status, body = call(http_event("GET", "/me", claims=claims_for("u-ghost")), lambda_context)
    assert status == 404 and body["error"]["code"] == "NOT_FOUND"


def test_patch_me_updates_fields(table, lambda_context):
    auth_sync.handler(confirm_event(sub="u-p"), lambda_context)
    status, body = call(http_event("PATCH", "/me", claims=claims_for("u-p"),
                                   body={"displayName": "  Dana ", "timezone": "Asia/Kolkata",
                                         "emailNotifications": False}), lambda_context)
    assert status == 200
    assert (body["displayName"], body["timezone"], body["emailNotifications"]) == ("Dana", "Asia/Kolkata", False)
    stored = db.get(keys.user_pk("u-p"), keys.PROFILE)
    assert stored["timezone"] == "Asia/Kolkata"


@pytest.mark.parametrize("payload,field", [
    ({"timezone": "Mars/Olympus"}, "timezone"),
    ({"displayName": ""}, "displayName"),
    ({"displayName": "x" * 51}, "displayName"),
    ({"isAdmin": True}, "isAdmin"),
    ({}, ""),
])
def test_patch_me_rejects_invalid_bodies(table, lambda_context, payload, field):
    auth_sync.handler(confirm_event(sub="u-v"), lambda_context)
    status, body = call(http_event("PATCH", "/me", claims=claims_for("u-v"), body=payload), lambda_context)
    assert status == 400 and body["error"]["code"] == "VALIDATION_ERROR"
    assert any(d["field"] == field for d in body["error"]["details"])


def test_patch_me_rejects_malformed_json(table, lambda_context):
    status, body = call(http_event("PATCH", "/me", claims=claims_for("u-v"), body="{not json"), lambda_context)
    assert status == 400 and body["error"]["code"] == "VALIDATION_ERROR"


def test_unknown_route_is_404(table, lambda_context):
    status, body = call(http_event("GET", "/nope", claims=claims_for("u")), lambda_context)
    assert status == 404 and body["error"]["code"] == "NOT_FOUND"
