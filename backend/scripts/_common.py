"""Helpers shared by the scripts: stack outputs, profile and stage safety checks."""

import json
import os
import sys
from pathlib import Path

import boto3

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "layers" / "common"))

REGION = "ap-southeast-2"
DEFAULT_PROFILE = "Manav_dev_"
TEST_USERS_FILE = Path(__file__).resolve().parent / ".test-users.json"  # gitignored


def session() -> boto3.Session:
    return boto3.Session(profile_name=os.environ.get("AWS_PROFILE", DEFAULT_PROFILE), region_name=REGION)


def guard_stage(stage: str, yes_prod: bool) -> None:
    if stage == "prod" and not yes_prod:
        sys.exit("Refusing to run against prod without --yes-prod.")


def stack_outputs(sess: boto3.Session, stage: str) -> dict:
    stack = sess.client("cloudformation").describe_stacks(StackName=f"secret-santa-{stage}")["Stacks"][0]
    return {o["OutputKey"]: o["OutputValue"] for o in stack.get("Outputs", [])}


def load_test_users() -> dict:
    return json.loads(TEST_USERS_FILE.read_text()) if TEST_USERS_FILE.exists() else {}


def save_test_users(users: dict) -> None:
    TEST_USERS_FILE.write_text(json.dumps(users, indent=2))
