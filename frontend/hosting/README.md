# Hosting on AWS Amplify (Gen 3, phase 8.4)

The app is an Amplify **Gen 3** app created once in the console and connected to GitHub. Its build
settings (root directory `frontend`, build command, output `dist`) live in the Amplify app
settings. Gen 3 has no console pages for rewrites or custom headers, so those are handled in code.

The free tier allows 2 environments, so they map to branches like this:

| Amplify environment | Branch | Backend stack       | URL                                              |
|---------------------|--------|---------------------|--------------------------------------------------|
| production          | `main` | `secret-santa-prod` | `https://secret-santa-e0blhm.amplify.app`        |
| preview             | `dev`  | `secret-santa-dev`  | `https://pevdruhhmv--secret-santa-e0blhm.amplify.app` |

Each environment has its own `VITE_*` variables. Never share them between the two, or a branch
would talk to the other stack.

## What lives in the repo
- **`/amplify.jsonc`:** `"spa_fallback": "/index.html"`, so opening or refreshing `/join/<code>`
  or `/exchanges/<id>` serves the app instead of a 404. `aws amplifygen3 local init` rewrites
  this file and drops the setting.
- **Security headers:** Gen 3 can't send custom response headers for a static site.
  - **CSP:** `frontend/csp.ts` adds a `<meta http-equiv="Content-Security-Policy">` tag at build
    time. Its `connect-src` allows only this branch's API (`VITE_API_URL`) and Cognito.
    Vite never inlines assets as `data:` URLs (`assetsInlineLimit: 0`), because `font-src 'self'`
    would block inlined fonts. The build fails if one appears.
  - **Framing:** a meta CSP can't use `frame-ancestors`, and there is no X-Frame-Options, so
    `src/main.tsx` refuses to render inside a frame.
  - **Referrer-Policy:** set by the `<meta name="referrer">` tag in `index.html`.
  - **HSTS and `nosniff`:** the platform already sends these.
- **`/amplify.yml`:** the Amplify Hosting build spec, kept in case the app reads it. Gen 3 moves
  build settings to the app settings and `amplify.jsonc`, and it ignores
  `AMPLIFY_MONOREPO_APP_ROOT`.

## Per-branch environment variables
`VITE_API_URL`, `VITE_USER_POOL_ID`, `VITE_USER_POOL_CLIENT_ID` and `VITE_STAGE` (`dev` or `prod`).
They come from the stack outputs `ApiUrl`, `UserPoolId` and `WebClientId`:
`aws cloudformation describe-stacks --stack-name secret-santa-<stage> --query "Stacks[0].Outputs"`.
The values end up in the public JS bundle, but they are kept out of the repo.

## Backend wiring (SSM, then redeploy the stack)
- `/secretsanta/<stage>/app-base-url` (String): the branch URL, used for invite and email links.
- `/secretsanta/<stage>/cors-origins` (StringList): the exact allowed origins.
  - dev: `http://localhost:5173` and the preview URL
  - prod: the production URL only (no localhost)

SSM values are read at deploy time, so run `sam build` and `sam deploy --config-env <stage>`
after changing them.
