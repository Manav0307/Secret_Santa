# Runbooks

What to do when an alert email from `ops-alerts-<stage>` arrives, or something looks wrong.

| Alert or symptom | Runbook |
|---|---|
| `santa-<stage>-engine-dlq-not-empty`, `notify-dlq-not-empty`, `stream-failures-not-empty` | [dlq-alarm.md](dlq-alarm.md) |
| `engine-queue-age`, `engine-errors`, `solver-errors`, `solver-unknown`, an exchange that doesn't move | [stuck-exchange.md](stuck-exchange.md) |
| `ses-bounce-rate`, `ses-complaint-rate`, "I didn't get the email" | [emails-not-arriving.md](emails-not-arriving.md) |
| `scheduler-errors`, a deadline passed but the phase didn't change | [missed-deadline.md](missed-deadline.md) |
| `api-5xx-rate`, `dynamodb-throttles`, `stream-iterator-age` | [stuck-exchange.md](stuck-exchange.md) (first section) |
| A leaked or old access key | [rotate-access-key.md](rotate-access-key.md) |
| Data deleted or corrupted by mistake | [pitr-restore.md](pitr-restore.md) |

## Before you start

- Everything runs from the laptop, in `backend/`, with the venv active and profile `Manav_dev_`:
  ```powershell
  cd backend; .\.venv\Scripts\Activate.ps1
  $env:AWS_PROFILE = "Manav_dev_"
  ```
- Replace `<stage>` with `dev` or `prod`. Scripts refuse prod unless you add `--yes-prod`.
- Dashboard: CloudWatch → Dashboards → `SecretSanta-<stage>`.
- Saved queries: CloudWatch → Logs Insights → Saved queries → `SecretSanta-<stage>/...`
  (`errors-by-function`, `slowest-routes`, `one-correlation-id`, `one-exchange-id`, `solver-runs`).
  Replace `REPLACE_ME` with the ID.
- Logs never contain assignments, restrictions, tokens or email addresses. Don't add them while
  debugging, and don't paste table items with `ASSIGN#` keys anywhere.
- An alarm that was set off on purpose (`smoke_phase7.py --alarms`) goes back to OK by itself at
  its next evaluation (5 minutes, 1 hour for SES).
