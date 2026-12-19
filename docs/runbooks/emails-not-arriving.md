# Emails are not arriving

**Alarms:** `ses-bounce-rate` (> 5%), `ses-complaint-rate` (> 0.1%). **Symptom:** "I didn't get
the email".

## Known and accepted

- The sender is a Gmail address sent through SES, so emails often land in **spam** (DMARC
  alignment). This is accepted for the project: ask people to check spam and mark it "not spam".
- While SES is in the **sandbox** (`EmailSandbox: "true"`, both stages until production access is
  granted), SES only delivers to verified addresses. In dev, `test1@example.com` is redirected to
  the verified inbox (SSM `/secretsanta/dev/email-redirects`); every other address is skipped with
  reason `sandbox`. The in-app notification is always created.

## 1. Did the app try to send it?

Find the person's notification (their user ID is in `GET /me`):

```powershell
aws dynamodb query --table-name SecretSanta-<stage> --key-condition-expression "PK = :pk AND begins_with(SK, :n)" --expression-attribute-values '{\":pk\":{\"S\":\"USER#<userId>\"},\":n\":{\"S\":\"NOTIF#\"}}' --projection-expression "kind, emailStatus, emailSkipReason, emailError, emailAttempts, createdAt" --no-scan-index-forward --max-items 10
```

| `emailStatus` / `emailSkipReason` | Meaning |
|---|---|
| `sent` | SES accepted it: check spam, then the SES side below |
| `skipped` / `opted_out` | the person turned emails off in their profile |
| `skipped` / `bounced` | an earlier email bounced or got a complaint: the address is blocked (`emailBounced` on the profile) |
| `skipped` / `sandbox` | SES sandbox: not a verified/redirected address |
| `skipped` / `in_app_only` | this kind never sends email |
| `retrying` / `failed` | SES error: see the notifier logs (`errors-by-function`) and dlq-alarm.md |
| still `pending` | the notifier didn't run: check `notify-<stage>` depth and notifier errors |

## 2. SES side

```powershell
aws sesv2 get-account --query "{prod:ProductionAccessEnabled, sending:SendingEnabled, quota:SendQuota}"
aws sesv2 get-suppressed-destination --email-address <address>   # on the suppression list?
```

- `SendingEnabled: false` means SES **paused** the account (bounce rate ≥ 10% or complaints
  ≥ 0.5%). Stop and find the cause before asking AWS to resume.
- A suppressed address: remove it only if the person confirms the address works:
  `aws sesv2 delete-suppressed-destination --email-address <address>`, and set
  `emailBounced` back to false on their profile.

## 3. Bounce or complaint alarm

1. CloudWatch → the dashboard's "Email (SES)" widget: which kinds bounced (`EmailsBounced`).
2. Bounces usually mean typos in sign-up addresses; complaints mean people marked the email as
   spam. Both are rates over the account's recent sends, so with very little traffic one bounce
   can trip the alarm: check the absolute numbers before acting.
3. The notifier already stops emailing a bounced or complaining address.

## 4. After SES production access is granted

Set `EmailSandbox: "false"` and `SendIntervalSeconds: "0.2"` for prod in `template.yaml`
(`StageConfig`), deploy prod, and send yourself a test (create an exchange and cancel it).
