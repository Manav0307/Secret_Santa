# Restoring the table from point-in-time recovery

`SecretSanta-<stage>` has point-in-time recovery (PITR): any second in the last 35 days can be
restored. A restore always creates a **new** table; the live table isn't touched. Use it after a
bad deploy or script corrupted or deleted data.

## 1. Stop the damage

If something is still writing bad data, stop it first: roll back the deploy
(`git checkout <good commit>` in `backend/`, then `sam build` and `sam deploy`), or disable the
engine's queue trigger:

```powershell
$uuid = aws lambda list-event-source-mappings --function-name fn-exchange-engine-<stage> --query "EventSourceMappings[0].UUID" --output text
aws lambda update-event-source-mapping --uuid $uuid --no-enabled
```

Messages wait in the queue (4 days) while it is disabled.

## 2. Pick the time and restore

```powershell
aws dynamodb describe-continuous-backups --table-name SecretSanta-<stage> --query "ContinuousBackupsDescription.PointInTimeRecoveryDescription"
aws dynamodb restore-table-to-point-in-time --source-table-name SecretSanta-<stage> --target-table-name SecretSanta-<stage>-restore --restore-date-time 2026-12-20T10:15:00Z --sse-specification-override Enabled=true,SSEType=KMS,KMSMasterKeyId=alias/secretsanta-<stage>
aws dynamodb wait table-exists --table-name SecretSanta-<stage>-restore
```

Choose a time just **before** the bad change (UTC). This takes minutes to an hour, depending on size.
The restored table has the same keys and indexes, but **no stream, TTL, PITR or tags**.

## 3. Choose how to recover

**A. Copy back what was lost (usually best).** Only the affected exchanges or users. Read the
items from the restored table and write them to the live table with a small script that uses
the same `santa` layer code. Never copy `ASSIGN#` items by hand into a terminal or a file: use
a script that copies them table to table.

**B. Switch to the restored table.** Only if most of the data is bad. It needs a template change:
point `TABLE_NAME` at the new table and turn on stream, TTL and PITR. This is a big change, so
plan it and test it on dev first.

## 4. Afterwards

- Turn the engine trigger back on: `aws lambda update-event-source-mapping --uuid $uuid --enabled`
- Run `replay_event.py --exchange <id>` for each affected exchange so schedules match the data.
- Delete the restore table when you're done (it costs storage):
  `aws dynamodb delete-table --table-name SecretSanta-<stage>-restore`
- Write down what happened and why.

## Practice

Do one restore on dev (step 2 with `dev`, then delete the restore table) so the steps are familiar
before you ever need them on prod.
