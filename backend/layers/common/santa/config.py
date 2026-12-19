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

# Infeasibility resolution (Phase 5, correction C6, values confirmed by Manav):
# a consent round closes at min(now + consentWindowHours, planningDeadline - buffer), and no round
# starts if it would last less than the minimum. prod: 6 h / 1 h; dev: 1 min / 1 min.
RESOLUTION_BUFFER_HOURS = 1 / 60 if FAST_SCHEDULES else 6.0
MIN_ROUND_HOURS = 1 / 60 if FAST_SCHEDULES else 1.0
SOLVER_TIME_LIMIT_S = 20        # first attempt
SOLVER_RETRY_TIME_LIMIT_S = 50  # after a timeout (fn-solver has 60 s)
SOLVER_RETRY_DELAY_MINUTES = 2

# Reminders (Phase 6, design §5.4): hours before the deadline they point at. dev is scaled down
# with the other dev minimums (2 min registration / planning, 3 min purchase).
REMINDER_OFFSET_HOURS = (
    {"registration": 1 / 60, "draw": 1 / 60, "finalize": 1 / 60, "exchange": 2 / 60} if FAST_SCHEDULES
    else {"registration": 24.0, "draw": 6.0, "finalize": 24.0, "exchange": 48.0})

# Notifications (Phase 6, design §5.3, §11.1)
NOTIFY_QUEUE_URL = os.environ.get("NOTIFY_QUEUE_URL", "")
SES_SENDER = os.environ.get("SES_SENDER", "")
SES_CONFIG_SET = os.environ.get("SES_CONFIG_SET", f"santa-{STAGE}")
# SES sandbox: only verified addresses receive mail. dev redirects chosen test users to a verified
# inbox (EMAIL_REDIRECTS, JSON {"from@x": "to@y"}, kept in SSM) and skips every other address.
EMAIL_SANDBOX = os.environ.get("EMAIL_SANDBOX", "false").lower() == "true"
EMAIL_REDIRECTS_JSON = os.environ.get("EMAIL_REDIRECTS", "{}")
SEND_INTERVAL_S = float(os.environ.get("SEND_INTERVAL_S", "0"))  # per notifier instance (SES rate limit)

# Cognito user pool (account deletion deletes the login, Phase 7)
USER_POOL_ID = os.environ.get("USER_POOL_ID", "")

# Days after a terminal state before an exchange is purged (design §5.4)
PURGE_AFTER_DAYS = int(os.environ.get("PURGE_AFTER_DAYS", "90"))

# Delay between exchangeAt and automatic completion (48 h in prod; shortened in dev, correction C7)
COMPLETION_DELAY_HOURS = float(os.environ.get("COMPLETION_DELAY_HOURS", "48"))
