# A deadline was missed

**Alarm:** `scheduler-errors`. **Symptom:** registration (or planning, or the exchange date)
passed but the exchange is still in the old phase.

## How deadlines work

Every deadline has two triggers that send the **same** message to the engine queue:

1. a one-time EventBridge Scheduler schedule `ex-<id>-<kind>` in the group `secret-santa-<stage>`;
2. the safety-net sweep, `fn-scheduler` every 5 minutes, which finds overdue exchanges through
   GSI2 (`SCHED#<status>`).

The queue drops the duplicate, and the engine ignores a deadline that no longer applies. So a
single missed trigger fixes itself within 5 minutes. A deadline is only really missed when both fail.

## 1. Is the sweep running?

```powershell
aws logs tail /aws/lambda/fn-scheduler-<stage> --since 30m --format short
```

You should see a `scheduler run done` line every 5 minutes. Errors there set off `scheduler-errors`;
the saved query `errors-by-function` shows the exception.

## 2. Does the exchange have its schedules?

```powershell
aws scheduler list-schedules --group-name secret-santa-<stage> --name-prefix ex-<id>- --query "Schedules[].Name"
```

## 3. Fix

```powershell
python scripts/replay_event.py --stage <stage> --exchange <id>
```

`SCHEDULE_SYNC` re-creates the schedules and sends any deadline that is already due straight to
the engine. To re-send one specific deadline exactly as its schedule would:

```powershell
python scripts/replay_event.py --stage <stage> --exchange <id> --deadline registration_close
```

(`registration_close`, `draw_autostart`, `planning_close`, `complete`.)

## 4. Confirm

Check the exchange status again after a minute (see stuck-exchange.md, step 1). If the engine
received the message but did nothing, its log line says why (`one-exchange-id`).
