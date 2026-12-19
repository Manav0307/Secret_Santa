# Security review (Phase 7)

Scope: every API route, the event-driven functions, IAM, secrets, logging. Date: December 2026.

## Checked

| Area | Result |
|---|---|
| **Authentication** | Every route except `GET /health` needs a Cognito ID token (JWT authorizer on the HTTP API; issuer and audience checked). prod accepts only the web client's tokens. |
| **Authorization / IDOR** | Every `/exchanges/{id}/...` route goes through `auth.load_exchange` (looks up `MEMBER#<jwt sub>`, so another person's exchange is a 404) and then `require_member` or `require_organizer`. Participant, restriction, incident and notification IDs are always checked against the caller. `my-assignment` and `gift-plan` build every key from the caller's own membership, never from the request. |
| **Assignment secrecy** | No route returns the mapping. IAM denies `ASSIGN#` keys to every function except the engine, `fn-api-wishlist` (own assignment only) and the scheduler (delete only). `scripts/check_assign_fence.py` checks this. The organizer never sees names, restriction IDs or edges in the resolution summary. |
| **Input validation** | Every body is a strict Pydantic model (unknown fields rejected, lengths bounded); path IDs are validated before use; invite codes must match `^[0-9A-Za-z]{22}$`. |
| **Abuse limits** | Stage throttling 50 rps / burst 100, invite routes 5 / 10; per-user limits: 10 organized, 25 participating, 10 invite rotations a day, 10 incidents per person per exchange. |
| **Secrets** | No secrets in code or the repo: the cursor HMAC key is in Secrets Manager, the sender and alert addresses are in SSM. Test passwords only in the gitignored `scripts/.test-users.json`. |
| **IAM least privilege** | API functions: item-level DynamoDB actions, Scan denied. Engine: Cognito `AdminDeleteUser` on its own pool only, schedules only in its own group, `PassRole` only to Scheduler. |
| **Logging** | Powertools redaction; no tokens, email addresses, assignments or restriction details in logs (`scripts/scan_logs.py` checks a test run's logs). Access logs never contain the `Authorization` header. Every log group has a retention period. |
| **Data at rest / in transit** | Table encrypted with its own KMS key, PITR on, deletion protection in prod; SQS SSE; HTTPS only. |
| **Account deletion** | Blocked while the person organizes a running exchange or is active in a finalized one. Otherwise withdrawn through the normal flow, personal data deleted, history anonymized (SHA-256 of the user ID), Cognito user deleted. |

## Fixed during the review

1. **A pending deletion could be cancelled silently.** Between `DELETE /me` (202) and the engine
   running, the person could create or join an exchange; the engine would then find a blocker
   and drop the request. Now nothing new can start while a deletion is pending (403), and a
   repeated `DELETE /me` is harmless.
2. **A still-valid token after deletion could recreate the profile.** ID tokens live up to 60
   minutes. The deleted profile is replaced by a 2-day tombstone, so profile-based routes return
   403 and membership-based routes return 404.

## Accepted risks

| Risk | Why it's accepted |
|---|---|
| No WAF (HTTP APIs can't have one) | Throttling and per-user limits are enough for a prototype; CloudFront + WAF was considered and declined (cost). |
| Emails land in spam | Gmail sender through SES fails DMARC alignment; a custom domain was declined. |
| SES sandbox in prod | Until production access is granted, prod emails only reach verified addresses. In-app notifications always work. |
| dev and prod in one AWS account | Separate stacks, names and IAM scopes per stage; a second account was out of scope. |
| Small exchanges reveal more | With 3 participants, anyone can guess more about the mapping. Minimum stays 3 by decision. |
| Up to 60 min of token validity after deletion | Mitigated as described above; tokens can't be revoked per user without a token-check on every request. |
| Audit items keep participant IDs | They're random IDs with no link to the person once the account is deleted (the user ID is hashed). |
