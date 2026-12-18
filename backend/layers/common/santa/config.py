"""Runtime configuration, read from environment variables set by template.yaml."""

import os

STAGE = os.environ.get("STAGE", "dev")
TABLE_NAME = os.environ.get("TABLE_NAME", f"SecretSanta-{STAGE}")
APP_BASE_URL = os.environ.get("APP_BASE_URL", "http://localhost:5173")
CURSOR_SECRET_ID = os.environ.get("CURSOR_SECRET_ID", f"secretsanta/{STAGE}/cursor-key")

# Only set for local tests / DynamoDB Local; never set in AWS.
DYNAMODB_ENDPOINT = os.environ.get("DYNAMODB_ENDPOINT") or None

# Event backbone (Phase 3): engine queue and EventBridge Scheduler settings
ENGINE_QUEUE_URL = os.environ.get("ENGINE_QUEUE_URL", "")
ENGINE_QUEUE_ARN = os.environ.get("ENGINE_QUEUE_ARN", "")
STREAM_FAILURES_QUEUE_URL = os.environ.get("STREAM_FAILURES_QUEUE_URL", "")
SCHEDULE_GROUP = os.environ.get("SCHEDULE_GROUP", f"secret-santa-{STAGE}")
SCHEDULER_ROLE_ARN = os.environ.get("SCHEDULER_ROLE_ARN", "")

# Draw engine (Phase 4)
SOLVER_FUNCTION_NAME = os.environ.get("SOLVER_FUNCTION_NAME", f"fn-solver-{STAGE}")

# Per-user limits (design §3.1)
MAX_ORGANIZED_ACTIVE = 10
MAX_PARTICIPATING_ACTIVE = 25

# dev only: minute-level minimum phase durations so a full exchange can be tested in under an
# hour (correction C7). Never "true" in prod.
FAST_SCHEDULES = os.environ.get("FAST_SCHEDULES", "false").lower() == "true"

# Days after a terminal state before an exchange is purged (design §5.4)
PURGE_AFTER_DAYS = int(os.environ.get("PURGE_AFTER_DAYS", "90"))

# Delay between exchangeAt and automatic completion (48 h in prod; shortened in dev, correction C7)
COMPLETION_DELAY_HOURS = float(os.environ.get("COMPLETION_DELAY_HOURS", "48"))
