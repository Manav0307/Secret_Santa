"""Create confirmed Cognito test users (no email is sent) and their profile items.

Usage (from backend/, with the venv active):
    python scripts/create_test_user.py --email alice@example.com --name Alice
    python scripts/create_test_user.py --count 5            # test1..test5@example.com

Passwords are generated and stored only in scripts/.test-users.json (gitignored), which
get_token.py reads. They are never printed.
"""

import argparse
import secrets
import string

from _common import guard_stage, load_test_users, save_test_users, session, stack_outputs
from botocore.exceptions import ClientError


def _password() -> str:
    alphabet = string.ascii_letters + string.digits
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(20))
        if any(c.islower() for c in pw) and any(c.isupper() for c in pw) and any(c.isdigit() for c in pw):
            return pw


def create(sess, outputs: dict, table_name: str, email: str, name: str | None, users: dict) -> None:
    from santa import profiles  # imported after _common adds the layer to sys.path

    cognito = sess.client("cognito-idp")
    pool = outputs["UserPoolId"]
    email = email.lower()
    password = users.get(email) or _password()
    attrs = [{"Name": "email", "Value": email}, {"Name": "email_verified", "Value": "true"}]
    if name:
        attrs.append({"Name": "name", "Value": name})
    try:
        resp = cognito.admin_create_user(UserPoolId=pool, Username=email, UserAttributes=attrs,
                                         MessageAction="SUPPRESS")
        sub = next(a["Value"] for a in resp["User"]["Attributes"] if a["Name"] == "sub")
        status = "created"
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "UsernameExistsException":
            raise
        user = cognito.admin_get_user(UserPoolId=pool, Username=email)
        sub = next(a["Value"] for a in user["UserAttributes"] if a["Name"] == "sub")
        status = "already existed"
    cognito.admin_set_user_password(UserPoolId=pool, Username=email, Password=password, Permanent=True)
    users[email] = password

    # AdminCreateUser doesn't fire PostConfirmation, so create the profile here.
    table = sess.resource("dynamodb").Table(table_name)
    try:
        table.put_item(Item=profiles.new_profile_item(sub, email, name),
                       ConditionExpression="attribute_not_exists(PK)")
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
    print(f"{email}: {status} (sub {sub})")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--email")
    parser.add_argument("--name")
    parser.add_argument("--count", type=int, help="create test1..testN@example.com")
    parser.add_argument("--stage", default="dev", choices=["dev", "prod"])
    parser.add_argument("--yes-prod", action="store_true")
    args = parser.parse_args()
    guard_stage(args.stage, args.yes_prod)
    if not args.email and not args.count:
        parser.error("give --email or --count")

    sess = session()
    outputs = stack_outputs(sess, args.stage)
    users = load_test_users()
    targets = [(args.email, args.name)] if args.email else []
    targets += [(f"test{i}@example.com", f"Test User {i}") for i in range(1, (args.count or 0) + 1)]
    try:
        for email, name in targets:
            create(sess, outputs, outputs["TableName"], email, name, users)
    finally:
        save_test_users(users)


if __name__ == "__main__":
    main()
