# Secret Santa Platform

A serverless Secret Santa gift-exchange platform on AWS (Lambda, API Gateway HTTP API, Cognito,
DynamoDB, SQS, EventBridge Scheduler, SES), deployed with AWS SAM.

## Repository layout
```
backend/
  template.yaml          SAM template (all AWS resources)
  samconfig.toml         profile Manav_dev_, region ap-southeast-2, dev/prod stacks
  layers/common/santa/   shared code (keys, db, auth, state machine, events, audit, ...)
  functions/<name>/      one folder per Lambda function
  solver/                solver container image (Phase 4)
  scripts/               test-user and ops scripts
  tests/                 pytest (unit + DynamoDB Local integration)
docs/runbooks/           operations how-tos (Phase 7)
frontend/                Amplify frontend (Phase 8)
```

## Local development (Windows, PowerShell)
```powershell
cd backend
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
docker compose up -d          # DynamoDB Local on :8000 (Docker Desktop must be running)
ruff check .
pytest
```

## Deploy (laptop only, profile Manav_dev_)
```powershell
cd backend
sam build                     # builds in a Linux container (Docker required)
sam deploy --config-env dev   # prod: sam deploy --config-env prod (shows the change set)
```

## Test users (dev)
```powershell
python scripts/create_test_user.py --count 3
$t = python scripts/get_token.py --email test1@example.com
curl.exe -H "Authorization: Bearer $t" "<ApiUrl>/me"
```
Credentials never go into the repo: AWS keys stay in `~/.aws/`, app settings in SSM Parameter
Store and secrets in Secrets Manager.
