"""Print a Cognito ID token for a test user (dev only, via the cli-tests app client).

Usage:
    python scripts/get_token.py --email alice@example.com
PowerShell example:
    $t = python scripts/get_token.py --email test1@example.com
    curl.exe -H "Authorization: Bearer $t" "$api/me"
"""

import argparse
import sys

from _common import load_test_users, session, stack_outputs


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--email", required=True)
    args = parser.parse_args()
    email = args.email.lower()

    password = load_test_users().get(email)
    if not password:
        sys.exit(f"{email} is not in scripts/.test-users.json; create it with create_test_user.py first.")
    sess = session()
    outputs = stack_outputs(sess, "dev")
    resp = sess.client("cognito-idp").initiate_auth(
        ClientId=outputs["CliTestsClientId"],
        AuthFlow="USER_PASSWORD_AUTH",
        AuthParameters={"USERNAME": email, "PASSWORD": password},
    )
    print(resp["AuthenticationResult"]["IdToken"])


if __name__ == "__main__":
    main()
