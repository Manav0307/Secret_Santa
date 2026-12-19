# Hosting on AWS Amplify (phase 8.4)

The Amplify app was created once in the Amplify console (not in `template.yaml`). The build itself
is defined in code, in `/amplify.yml` (monorepo, `appRoot: frontend`). The build runs lint,
typecheck, tests and then `vite build`, and publishes `dist/`.

| Branch | Backend stack       | URL                                    |
|--------|---------------------|----------------------------------------|
| `dev`  | `secret-santa-dev`  | `https://dev.<appId>.amplifyapp.com`   |
| `main` | `secret-santa-prod` | `https://main.<appId>.amplifyapp.com`  |

## Console settings (copy from this folder)
- **Rewrites and redirects → Manage → Open text editor:** paste `rewrites.json`. Without it, opening
  or refreshing `/join/<code>` or `/exchanges/<id>` returns 404.
- **Custom headers:** paste `custom-headers.yml`, with both API origins filled in.
- **Environment variables (per branch):** `VITE_API_URL`, `VITE_USER_POOL_ID`,
  `VITE_USER_POOL_CLIENT_ID` and `VITE_STAGE` (`dev` or `prod`). Take the values from the stack
  outputs `ApiUrl`, `UserPoolId` and `WebClientId`:
  `aws cloudformation describe-stacks --stack-name secret-santa-<stage> --query "Stacks[0].Outputs"`.
  These values end up in the public JS bundle anyway, but they are kept out of the repo.

## Backend wiring (SSM, then redeploy the stack)
- `/secretsanta/<stage>/app-base-url` (String): the branch URL. Used for invite and email links.
- `/secretsanta/<stage>/cors-origins` (StringList): the exact allowed origins.
  - dev: `http://localhost:5173,https://dev.<appId>.amplifyapp.com`
  - prod: `https://main.<appId>.amplifyapp.com`

SSM values are read at deploy time, so run `sam build` and `sam deploy --config-env <stage>`
after changing them.
