# A dead-letter queue is not empty

**Alarms:** `santa-<stage>-engine-dlq-not-empty`, `santa-<stage>-notify-dlq-not-empty`,
`santa-<stage>-stream-failures-not-empty`

A message failed 5 times (engine, notifier) or the stream router couldn't route an outbox item.
Nothing is lost: the message waits in the queue for 14 days.

## 1. Which queue, how many

```powershell
foreach ($q in "engine-dlq-<stage>.fifo", "notify-dlq-<stage>", "stream-failures-<stage>") {
  $url = aws sqs get-queue-url --queue-name $q --query QueueUrl --output text
  "$q " + (aws sqs get-queue-attributes --queue-url $url --attribute-names ApproximateNumberOfMessages --query Attributes.ApproximateNumberOfMessages --output text)
}
```

## 2. Find the cause

Logs Insights → `SecretSanta-<stage>/errors-by-function` (last 3 hours). Open the function with
errors and read the `exception` of the latest ERROR line. Then:

- **engine-dlq**: the body has `type` and `exchangeId` (or `userId` for `ACCOUNT_DELETION`). Look
  at that exchange with `one-exchange-id`. Common causes: a bug (fix and deploy first), the solver
  timing out repeatedly, or a deadline arriving while the exchange changed phase (harmless).
- **notify-dlq**: the body is `{userId, sk}` of a `NOTIF#` item. The SES error code is in the
  notifier logs and in the item's `emailError`. `TooManyRequestsException`/`Throttling` = sending too fast (raise `SendIntervalSeconds`);
  `AccountSendingPausedException` = SES paused the account (see emails-not-arriving.md).
- **stream-failures**: the body has `reason` and the item `keys` (no contents). A reason like
  "event is missing eventType, groupId or dedupId" means some code wrote a bad `EVT#` item: fix the writer.

## 3. Fix, then replay

- **engine-dlq**, after the fix is deployed:
  ```powershell
  python scripts/replay_event.py --stage <stage> --from-dlq --max 10
  ```
  Safe: every engine handler re-reads the exchange and ignores a message that no longer applies.
  If the message is obsolete (the exchange is already terminal), you can just purge the DLQ.
- **notify-dlq**: an email that failed 5 times is usually not worth re-sending; the in-app
  notification is already there. Purge it:
  `aws sqs purge-queue --queue-url <url>`. To re-send, use the SQS console's "Start DLQ redrive".
- **stream-failures**: look up the item by its keys in the table; if the change it describes
  must still happen, run `replay_event.py --exchange <id>` (SCHEDULE_SYNC makes the engine
  re-check the exchange). Then purge the queue.

## 4. Confirm

The alarm goes back to OK within 5 minutes of the queue being empty.
