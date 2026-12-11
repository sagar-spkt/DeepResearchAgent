# Web frontend

Next.js (App Router) UI built with [assistant-ui](https://www.assistant-ui.com/).
All data and access rules live in the FastAPI service; this app is a thin,
security-focused "backend for frontend".

| File | Role |
| --- | --- |
| `app/page.jsx` | The single-page UI: conversations and chat, document library, saved memory, admin tab. |
| `app/api/[...path]/route.js` | Proxies `/api/*` to FastAPI (`API_INTERNAL_URL`), adding the user's identity and rejecting cross-origin writes. |
| `app/auth/[action]/route.js` | Cognito sign-up/login/callback/logout using the OAuth code flow with PKCE. |
| `lib/auth.mjs` | Configuration checks, AES-GCM session cookie, PKCE, CSRF origin check. |
| `lib/sse.mjs` | Server-Sent Events parser with reconnect from the last event ID. |
| `lib/selection.mjs` | Guards against stale responses overwriting the currently selected conversation. |

## Run

```sh
cp .env.example .env.local   # APP_ENV=local, AUTH_MODE=local
npm ci
npm run dev                  # http://localhost:3000, expects the API on :8000
```

In local mode the server adds `X-Dev-User: demo@example.test` to API calls; it
refuses to start in that mode outside `APP_ENV=local`.

In AWS (`AUTH_MODE=cognito`) it needs an HTTPS `APP_BASE_URL`, `COGNITO_DOMAIN`,
`COGNITO_CLIENT_ID` and a random `AUTH_SESSION_SECRET` (32+ characters); the
deploy script provides them through the `research-web-env` Secret. The access
token is kept encrypted in an HttpOnly, SameSite=Lax cookie and never reaches
browser JavaScript; the API verifies it again on every request.

Reports are rendered with react-markdown with raw HTML disabled.

## Checks

```sh
npm test         # node --test: session crypto, PKCE, CSRF, cookies, SSE, uploads
npm run build
```
