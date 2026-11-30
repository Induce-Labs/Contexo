# Feature: Extension sign-in

## Purpose

Make the browser extension the primary place to sign in to Contexo, hand a FastAPI-ready JWT to the extension, and let signed-in users open the web dashboard from the popup.

## How Neon Auth fits

Neon Managed Better Auth uses two different credentials:

| Credential | Where it lives | Used for |
|------------|----------------|----------|
| HttpOnly session cookie | Browser tab on the web app origin | Web dashboard session |
| EdDSA JWT (~15 min) | Returned via `set-auth-jwt` / `GET /api/auth/token` | FastAPI `Authorization: Bearer` |

The opaque value on `session.token` is **not** always a JWT. FastAPI rejects non-JWTs with `Invalid or expired access token` (`DecodeError`). Contexo therefore issues the JWT explicitly through `getAccessJwt()` before handing it to the extension or calling the API from the web app.

## Behaviour

1. Popup **Sign in** opens a normal browser tab: `/auth/extension?extension_id=<id>`.
2. That tab uses the real browser cookie jar (so the dashboard session works too).
3. User completes email/Google sign-in on the web app if needed.
4. Bridge page calls `getAccessJwt()`, then `chrome.runtime.sendMessage(extensionId, { type: "EXTENSION_AUTH", accessToken })`.
5. Service worker validates origin + JWT shape, stores the token, checks `GET /api/v1/me`.
6. Signed-in popup shows **Open dashboard**, **Sign out**, and save actions.

## Architecture decisions

- Prefer a normal tab over `chrome.identity.launchWebAuthFlow` so sign-in cookies land in the user’s regular profile (dashboard “just works”).
- Use `externally_connectable` for a one-time JWT handoff from the trusted web origin.
- Reject non-JWT strings before calling FastAPI.
- Extension sign-out clears extension storage only; it does not revoke the web cookie session.

## Locations

- JWT helper: `apps/web/src/lib/auth/access-token.ts`
- Bridge page: `apps/web/src/app/auth/extension/page.tsx`
- Extension worker: `apps/extension/src/background/service-worker.ts`
- Popup: `apps/extension/src/popup/Popup.tsx`
- Manifest: `apps/extension/manifest.config.ts` (`externally_connectable`, `tabs`)

## Configuration

| Variable | App | Notes |
|----------|-----|-------|
| `VITE_WEB_APP_ORIGIN` | Extension | Defaults to `http://localhost:3000` |
| `VITE_API_BASE_URL` | Extension | Defaults to `http://localhost:8000/api/v1` |

`externally_connectable.matches` must include the web origins that may hand off tokens (`localhost:3000`, production Vercel URL).

## Security notes

- External messages accepted only from allowlisted web origins.
- Only 3-part JWTs are stored.
- No Neon cookie secrets or Google client secrets enter the extension bundle.

## Known limitations

- JWT lifetime is still ~15 minutes server-side. The extension silently refreshes via `/auth/extension?silent=1` while the web cookie is valid.
- Extension storage is cleared only when the user clicks **Sign out** in the popup. Failed `/me` checks and expired JWTs do not sign the extension out.
- If the web session is gone, the popup stays signed in locally but saves may need **Reconnect**.
- Production builds must set `VITE_WEB_APP_ORIGIN` and keep `externally_connectable` in sync.

## Future improvements

- Optional “Sign out everywhere”.
