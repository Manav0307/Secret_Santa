"""Check the ASSIGN# IAM fence (design §7.6, correction C10) for every function role.

Evaluates each role's own identity policies (managed + inline) with the IAM policy simulator
(simulate-custom-policy). simulate-principal-policy can't be used here: the account is in an AWS
Organization whose SCPs the simulator can't see, so it reports "deny" for everything.
Usage:  python scripts/check_assign_fence.py [--stage dev]
"""

import argparse
import json
import sys
from urllib.parse import unquote

from _common import session

NO_TABLE_ACCESS = {"stream-router"}

# function -> {action: expected decision on an ASSIGN# key}
EXPECTED = {
    "api-me": {"dynamodb:GetItem": False},
    "api-exchanges": {"dynamodb:GetItem": False, "dynamodb:Query": False},
    "api-membership": {"dynamodb:GetItem": False},
    "api-restrictions": {"dynamodb:GetItem": False},
    "api-draw": {"dynamodb:GetItem": False, "dynamodb:PutItem": False},
    "api-resolution": {"dynamodb:GetItem": False, "dynamodb:Query": False},
    "api-incidents": {"dynamodb:GetItem": False, "dynamodb:Query": False},
    "notifier": {"dynamodb:GetItem": False, "dynamodb:UpdateItem": False},
    "auth-sync": {"dynamodb:PutItem": False},          # its only table permission
    "stream-router": {"dynamodb:GetItem": False},
    "scheduler": {"dynamodb:GetItem": False, "dynamodb:PutItem": False, "dynamodb:DeleteItem": True},
    "api-wishlist": {"dynamodb:GetItem": True, "dynamodb:PutItem": True},
    "exchange-engine": {"dynamodb:GetItem": True, "dynamodb:PutItem": True},
}


def role_policies(iam, role_name: str) -> list[str]:
    docs = []
    for p in iam.list_attached_role_policies(RoleName=role_name)["AttachedPolicies"]:
        pol = iam.get_policy(PolicyArn=p["PolicyArn"])["Policy"]
        doc = iam.get_policy_version(PolicyArn=p["PolicyArn"], VersionId=pol["DefaultVersionId"])
        docs.append(json.dumps(doc["PolicyVersion"]["Document"]))
    for name in iam.list_role_policies(RoleName=role_name)["PolicyNames"]:
        doc = iam.get_role_policy(RoleName=role_name, PolicyName=name)["PolicyDocument"]
        docs.append(json.dumps(doc) if isinstance(doc, dict) else unquote(doc))  # boto3 decodes it already
    return docs


def check_fence(sess, stage: str) -> int:
    iam, lam = sess.client("iam"), sess.client("lambda")
    account = sess.client("sts").get_caller_identity()["Account"]
    table = f"arn:aws:dynamodb:ap-southeast-2:{account}:table/SecretSanta-{stage}"
    failures = 0
    for fn, actions in EXPECTED.items():
        role_name = lam.get_function_configuration(FunctionName=f"fn-{fn}-{stage}")["Role"].rsplit("/", 1)[1]
        docs = role_policies(iam, role_name)
        for action, should_allow in actions.items():
            results = {}
            for key in ("ASSIGN#x#p", "EX#x"):
                r = iam.simulate_custom_policy(
                    PolicyInputList=docs, ActionNames=[action], ResourceArns=[table],
                    ContextEntries=[{"ContextKeyName": "dynamodb:LeadingKeys", "ContextKeyValues": [key],
                                     "ContextKeyType": "stringList"}])["EvaluationResults"][0]
                results[key] = r["EvalDecision"] == "allowed"
            # EX# keys must still work (proves the fence, not a missing allow, is what blocks ASSIGN#);
            # the stream router has no table access at all.
            ok = results["ASSIGN#x#p"] == should_allow and (results["EX#x"] or fn in NO_TABLE_ACCESS)
            failures += 0 if ok else 1
            verb = "allowed" if should_allow else "denied"
            print(f"  [{'PASS' if ok else 'FAIL'}] fn-{fn}: {action} on ASSIGN# {verb}"
                  + ("" if ok else f"  -> ASSIGN#={results['ASSIGN#x#p']} EX#={results['EX#x']}"))
    return failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", default="dev")
    args = parser.parse_args()
    failed = check_fence(session(), args.stage)
    print("ALL FENCE CHECKS PASSED" if not failed else f"{failed} FENCE CHECK(S) FAILED")
    sys.exit(1 if failed else 0)
