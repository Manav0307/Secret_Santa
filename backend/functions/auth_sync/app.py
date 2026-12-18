"""fn-auth-sync: Cognito PostConfirmation trigger -> create the user's profile item (design §2).

Safe if Cognito retries: the put only succeeds when the profile doesn't exist yet.
Must always return the event, otherwise Cognito fails the sign-up confirmation.
"""

from botocore.exceptions import ClientError

from santa import db, profiles
from santa.log import get_logger

logger = get_logger()


@logger.inject_lambda_context
def handler(event, context):
    if event.get("triggerSource") != "PostConfirmation_ConfirmSignUp":
        return event  # e.g. ConfirmForgotPassword: nothing to do

    attrs = event.get("request", {}).get("userAttributes", {})
    user_id = attrs.get("sub")
    if not user_id:
        logger.error("PostConfirmation event without sub")
        return event

    item = profiles.new_profile_item(user_id, attrs.get("email"), attrs.get("name"))
    try:
        db.table().put_item(Item=item, ConditionExpression="attribute_not_exists(PK)")
        logger.info("profile created", extra={"userId": user_id})
    except ClientError as exc:
        if not db.is_conditional_failure(exc):
            raise
        logger.info("profile already exists", extra={"userId": user_id})
    return event
