# An exchange is stuck, or the engine is failing

**Alarms:** `engine-queue-age` (oldest message > 5 min), `engine-errors`, `solver-errors`,
`solver-unknown`, and as a first look also `api-5xx-rate`, `dynamodb-throttles`,
`stream-iterator-age`. **Symptom:** an organizer says the draw never appears, or the phase didn't
change after a deadline.

## API 5xx, throttles, iterator age (quick checks)

- **api-5xx-rate:** `errors-by-function` → which API function. A 5xx is always a bug or an AWS
  outage (expected problems are 4xx). `slowest-routes` shows whether timeouts are involved.
- **dynamodb-throttles:** on-demand tables throttle only on sudden spikes or a hot partition.
  Check the dashboard's DynamoDB widgets; if it was a one-off spike, nothing to do.
- **stream-iterator-age:** the router is behind or failing. Check `fn-stream-router` errors; the
  stream keeps records 24 h, so a fix within that time loses nothing.

## 1. Look at the exchange

```powershell
aws dynamodb get-item --table-name SecretSanta-<stage> --key '{\"PK\":{\"S\":\"EX#<id>\"},\"SK\":{\"S\":\"META\"}}' --projection-expression "#s, version, registrationDeadline, planningDeadline, drawRequestedAt, drawStale, currentDrawVersion, activeCycle, activeRound, activeRoundExpiresAt, lastSolverResult" --expression-attribute-names '{\"#s\":\"status\"}'
```

Never read `ASSIGN#` items while debugging.

Then Logs Insights → `one-exchange-id` with the ID: the last engine lines tell what it did.

## 2. Common cases

| What you see | Meaning | Action |
|---|---|---|
| `PLANNING`, `drawRequestedAt` set, no draw, engine errors | the draw failed | fix the cause; `replay_event.py --exchange <id>` |
| `RESOLUTION_PENDING` with an open round | waiting for people to answer | normal; the round expires on its own (`activeRoundExpiresAt`) |
| `solver-unknown` alarm / `lastSolverResult: UNKNOWN` | the solver hit its time limit | one retry is automatic after 2 min; if it fails again the organizer is told. Check `solver-runs` for the durations |
| `drawStale: true` for minutes | a withdrawal's redraw didn't run | `replay_event.py --exchange <id>` |
| messages for one exchange pile up (queue age) | the first message keeps failing and blocks its FIFO group | see dlq-alarm.md; after 5 attempts it moves to the DLQ and the group continues |
| deadline passed, phase unchanged | see missed-deadline.md | |

## 3. Nudge it

```powershell
python scripts/replay_event.py --stage <stage> --exchange <id>
```

This sends `SCHEDULE_SYNC`: the engine re-creates the deadline schedules and sends any deadline
that is already due to itself. It is always safe to run.

## 4. Last resort

If an exchange can't be saved, the organizer can cancel it (`POST /exchanges/<id>/cancel`); if the
organizer is unreachable, cancel it as them only with their agreement. Write down what happened.
