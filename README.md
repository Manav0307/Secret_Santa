# 🎄 Secret Santa

**A private, fair and dropout-proof gift exchange for friends in different cities, fully serverless on AWS.**

Set a budget, invite friends with one link, share wishlists privately and let everyone see only
who *they* drew. The hard parts are handled for you: **valid draws when some pairs are
off-limits**, and **late dropouts without revealing anyone's assignment**.

**Live app:** https://secret-santa-e0blhm.amplify.app

![Architecture](docs/architecture.png)

---

## Why it's different

### 1. Off-limits pairs: a real solver, not shuffle-and-retry
A Secret Santa draw is a **perfect matching**: everyone gives once, everyone receives once, nobody
draws themselves, and no restricted pair appears.

- **Fair random draws.** A dedicated solver container models the draw as an *assignment problem*
  with random costs (SciPy `linear_sum_assignment`). Every result is checked before it's saved:
  it must be a permutation with no self-pair and no forbidden pair.
- **Impossible draws are resolved by consent, not by force.** When restrictions make any draw
  impossible, **Google OR-Tools CP-SAT** finds the *fewest* restrictions to relax, and then the
  fewest people affected.
  - Only those people get a private, neutral request.
  - A decline **locks** that restriction, and the solver looks for the next-best option.
  - Equally good options are chosen by a deterministic tie-break.
  - If no solution can exist even with every allowed relaxation, the system proves it and
    closes the exchange honestly.

![A valid draw with an off-limits pair](docs/draw-restrictions.png)

### 2. Late dropouts: nothing is revealed
Redrawing everyone after a dropout would let people compare notes and work out the old
assignments. Instead a **minimum-change redraw** keeps every pair it can, so only the person who
was giving to the dropout gets a new match.

- **Crash-safe:** the new draw is *staged*, then switched in **one atomic DynamoDB transaction**.
  Readers never see a half-written draw, even if a function crashes midway, and a sweep cleans up
  abandoned stages.
- **Locked when it matters:** dropouts are allowed until the draw is finalized at the planning
  deadline. After that, matches are locked so people can buy gifts with confidence.

### 3. Privacy enforced by the infrastructure, not just the UI
- Each person sees **only their own recipient**. Your wishlist is visible only to the person
  who drew you.
- **The organizer can't see the mapping.** There is no API route that returns it, and an explicit
  **IAM deny** stops every Lambda except three from reading assignment items.
- During resolution the organizer sees only aggregates: no names, no restriction details.
- Logs are **scanned automatically** for emails, tokens, assignments and restriction details.

---

## Features
- Exchanges with **budget, currency, time zone**, registration and planning deadlines, and an
  automatic or manual draw start
- **Invite links** (rotatable, rate-limited) and a join flow that survives sign-in
- **Private wishlists** (up to 25 items, safe links only) and a personal **gift plan**
- **Restrictions** ("I won't give to…") between participants
- A **reveal** of your assignment, plus your recipient's wishlist
- The **resolution flow** for impossible draws: consent requests, rounds, locks, and a risk
  indicator for the organizer
- **Countdowns**, live status polling, **in-app and email notifications** and reminders
- **Incidents** (for example "gift not received") after the draw is finalized
- **Account deletion** with data cleanup and audit anonymization; data retention purge
- Responsive React UI that works on phones

---

## Architecture and data flow

| Layer | Services |
|---|---|
| Frontend | React 19, Vite, Tailwind, TanStack Query, hosted on **AWS Amplify** |
| Auth | **Amazon Cognito** (SRP sign-in, JWT), HTTP API JWT authorizer |
| API | **API Gateway HTTP API** → 8 API **Lambda** functions (Python 3.13) |
| Data | **DynamoDB** single-table design, Streams, point-in-time recovery |
| Async core | DynamoDB Streams → **SQS FIFO** (one ordered lane per exchange) → exchange engine Lambda |
| Solver | Container-image Lambda: SciPy assignment, minimum-change, OR-Tools CP-SAT relaxation |
| Time | **EventBridge Scheduler**: per-exchange deadlines, reminders, round expiry, solver retry |
| Email | **Amazon SES** templates and the notifier Lambda (bounce and complaint handling) |
| Ops | CloudWatch dashboard, alarms → SNS, saved Logs Insights queries, X-Ray on every Lambda |

**The flow:**
1. An API call changes state **and** writes an `EVT#` event in the **same transaction**, so
   nothing is ever lost between the API and the engine.
2. DynamoDB Streams forward only `EVT#` items to the SQS FIFO queue, grouped by exchange.
   Withdrawals, deadlines and draw requests for one exchange are processed **strictly in order**
   and can never race.
3. The engine handles one event at a time with version-checked writes, which makes it
   idempotent: retries are safe.
4. It calls the solver, which has **no database access**, and commits the result.
5. Notifications are stored as items, then delivered in the app and by SES email.

---

## Repository layout
```
backend/
  template.yaml          SAM template (every AWS resource)
  samconfig.toml         dev and prod stack settings
  layers/common/santa/   shared code (keys, db, auth, state machine, events, audit, ...)
  functions/<name>/      one folder per Lambda function
  solver/                solver container (assignment, minimum-change, CP-SAT)
  scripts/               test users, smoke tests, demo seed, log scan, event replay
  tests/                 pytest (unit, plus integration against DynamoDB Local)
frontend/                React app (Vite); hosting notes in frontend/hosting/
docs/                    architecture, security review, runbooks, demo assets
phases/                  the build plan, phase by phase
amplify.yml, amplify.jsonc   Amplify build spec and SPA fallback
```

---

## Running it locally (Windows, PowerShell)

**Backend tests**
```powershell
cd backend
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
docker compose up -d          # DynamoDB Local on :8000 (Docker Desktop must be running)
ruff check .
pytest
```

**Frontend** (Node 20.19 or later)
```powershell
cd frontend
npm ci
copy .env.example .env.local  # fill in from the dev stack outputs (see the file)
npm run dev                   # http://localhost:5173, using the dev API
npm run lint; npm run typecheck; npm test; npm run build
```

---

## Deployment
**Backend** (from the laptop only, profile `Manav_dev_`; CI has no AWS credentials)
```powershell
cd backend
sam build
sam deploy --config-env dev     # prod: sam deploy --config-env prod (shows the change set first)
```

**Frontend:** AWS Amplify (Gen 3) builds from GitHub.
- The `dev` branch deploys to the preview environment, wired to the dev stack. `main` deploys to
  production, wired to the prod stack.
- Each environment gets its own `VITE_*` variables.
- Every build runs lint, typecheck, tests and `vite build`.
- See [`frontend/hosting/README.md`](frontend/hosting/README.md).

**Per-stage settings** live in SSM Parameter Store and are read at deploy time:
- `/secretsanta/<stage>/app-base-url`: the base URL for invite and email links;
- `/secretsanta/<stage>/cors-origins`: the exact allowed origins, never `*`;
- the SES sender and the ops alert email.

---

## Quality and security
- **About 880 automated tests:** about 600 backend (pytest, including solver property tests,
  concurrency, crash safety, privacy and the IAM fence) and about 280 frontend (Vitest, Testing
  Library, MSW).
- **CI:** GitHub Actions runs `ruff` and `pytest` against DynamoDB Local on every push.
- **Separate dev and prod stacks.** Prod has termination protection, table deletion protection
  and point-in-time recovery.
- **Web security:**
  - a strict **Content-Security-Policy**: the app may talk only to its own API and Cognito, with
    no inline scripts and no `eval`;
  - exact CORS origins and frame-busting;
  - HSTS and `nosniff` from the platform.
- **API protection:**
  - stage and route throttling (strict on invite endpoints) and per-user limits;
  - idempotency keys and `If-Match` optimistic concurrency.
- **Secrets:** none in the repo. AWS keys stay in `~/.aws`, settings in SSM, and secrets in
  Secrets Manager.
- **Operations:**
  - [runbooks](docs/runbooks/README.md) for DLQ alarms, stuck exchanges, missed deadlines, email
    delivery, key rotation and PITR restore;
  - `scripts/replay_event.py` re-sends an event safely, because the engine is idempotent.
- Full review: [`docs/security-review.md`](docs/security-review.md).

---

## Useful scripts (`backend/scripts/`)
| Script | What it does |
|---|---|
| `create_test_user.py`, `get_token.py` | create confirmed test users, get a JWT |
| `seed_demo.py` | demo users plus one exchange in each phase (`--check`, `--cleanup`) |
| `smoke_prod.py --yes-prod` | end-to-end smoke test against prod |
| `scan_logs.py` | log retention plus a scan for private data in recent logs |
| `replay_event.py` | re-send an exchange's event to the engine |

Test-user passwords are kept only in the gitignored `backend/scripts/.test-users.json`.
