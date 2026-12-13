# Local development setup

## Prerequisites

- Node.js 20+
- npm 10+
- Python 3.11+
- Chrome (for loading the extension)

## Repository layout

```text
contexo/
├── apps/web          # Next.js dashboard
├── apps/api          # FastAPI backend
├── apps/extension    # Chrome extension (Vite + CRXJS)
├── packages/contracts
├── db/migrations
└── docs/
```

## 1. Install JavaScript workspaces

From the repository root:

```bash
npm install
```

## 2. API virtualenv and dependencies

```bash
cd apps/api
python -m venv .venv
.\.venv\Scripts\activate          # Windows
# source .venv/bin/activate       # macOS/Linux
pip install -r requirements.txt
copy .env.example .env            # Windows
# cp .env.example .env            # macOS/Linux
```

Start the API:

```bash
cd apps/api
.\.venv\Scripts\uvicorn.exe app.main:app --reload --no-access-log --port 8000
```

Health check: [http://localhost:8000/api/v1/health](http://localhost:8000/api/v1/health)

## 3. Web dashboard

```bash
copy apps\web\.env.example apps\web\.env.local
npm run dev:web
```

Open [http://localhost:3000](http://localhost:3000) (redirects to `/categories`).

## 4. Browser extension

```bash
npm run dev:extension
```

In Chrome: `chrome://extensions` → enable Developer mode → **Load unpacked** → select `apps/extension/dist` (CRXJS writes the extension build there during `vite` / `vite build`).

`npm run dev:extension` runs `vite build --watch` (not Vite serve). That emits a real IIFE content script without Vite’s page HMR client, which otherwise floods `chrome-extension://invalid/` after extension reloads. After the watch rebuild finishes, click **Reload** on the Contexo card in `chrome://extensions`, then hard-refresh open tabs.

## Environment variables

See root `.env.example` and per-app `.env.example` files. Never commit real secrets. Do not prefix secrets with `NEXT_PUBLIC_`.

The API requires `PROVIDER_TOKEN_ENCRYPTION_KEY` before it can store or read provider credentials. Generate a URL-safe base64 value from 32 random bytes and keep it in the API's server-side secret manager. Never commit the key. Losing it makes existing encrypted provider credentials unreadable.

To enable Drive or OneDrive, register the callback URLs and configure `WEB_APP_ORIGIN`, `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `GOOGLE_OAUTH_REDIRECT_URI`, and/or the corresponding `MICROSOFT_OAUTH_*` values in `apps/api/.env`. OAuth settings and scope details are in [Phase 2 OAuth setup](./phase2-oauth-setup.md). The redirect URI must match the API's actual local port and the provider app registration exactly.

## Neon

Project is linked via `.neon` / `neon.ts` (region `aws-ap-southeast-1`).

1. Prefer the **`development`** branch for local schema work.
2. Pull env (writes Neon vars only; does not print secrets to stdout beyond CLI status):

```bash
npx neon env pull --branch development --file apps/api/.env -e DATABASE_URL -e DATABASE_URL_UNPOOLED -e NEON_BRANCH -e NEON_BRANCH_ID -e NEON_AUTH_BASE_URL -e NEON_AUTH_JWKS_URL
```

3. Apply migrations from `apps/api`:

```bash
.\.venv\Scripts\python.exe scripts\apply_migration.py db/migrations/001_phase1_core_schema.sql
.\.venv\Scripts\python.exe scripts\apply_migration.py db/migrations/002_add_instagram_source_section.sql
.\.venv\Scripts\python.exe scripts\apply_migration.py db/migrations/003_search_index.sql
.\.venv\Scripts\python.exe scripts\apply_migration.py db/migrations/004_search_domain_tokens.sql
.\.venv\Scripts\python.exe scripts\apply_migration.py db/migrations/005_recent_activity.sql
.\.venv\Scripts\python.exe scripts\apply_migration.py db/migrations/006_recent_activity_optional.sql
.\.venv\Scripts\python.exe scripts\apply_migration.py db/migrations/008_spaces.sql
.\.venv\Scripts\python.exe scripts\apply_migration.py db/migrations/009_uploaded_file_type.sql
.\.venv\Scripts\python.exe scripts\apply_migration.py db/migrations/010_system_format_folders.sql
# Phase 2 provider OAuth state migration (apply when beginning the provider DB rollout):
# .\.venv\Scripts\python.exe scripts\apply_migration.py db/migrations/007_provider_oauth_state.sql
```

4. Readiness: `GET http://localhost:8000/api/v1/ready`

Schema details: [database-schema.md](./database-schema.md).

If Neon CLI auth expires: `npx neon login`.

### Neon Object Storage (API)

Set these in `apps/api/.env` for presigned upload/download endpoints:

- `NEON_STORAGE_ENDPOINT`
- `NEON_STORAGE_REGION` (default `aws-ap-southeast-1`)
- `NEON_STORAGE_ACCESS_KEY_ID`
- `NEON_STORAGE_SECRET_ACCESS_KEY`
- `NEON_STORAGE_BUCKET`
- `NEON_STORAGE_PRESIGN_TTL_SECONDS` (default `900`)

## Auth (web)

Ensure `apps/web/.env.local` has:

- `NEON_AUTH_BASE_URL` (from `neon env pull` / development branch)
- `NEON_AUTH_COOKIE_SECRET` (generate with `openssl rand -base64 32` or Node crypto; never commit)

Then:

```bash
npm run dev:web
```

Open `/auth/sign-up` or `/auth/sign-in`. Protected pages redirect to sign-in when logged out.

Authenticated API calls to FastAPI need `Authorization: Bearer <session.token>` from `authClient.getSession()` (see JWT plugin docs). `GET /api/v1/me` exercises this.

## Extension sign-in

Sign-in starts from the extension popup and completes in a normal browser tab (so the dashboard cookie session is created too).

1. Run the web app and API locally.
2. Load/reload the unpacked extension from `apps/extension/dist`.
3. Popup → **Sign in** → finish email/Google sign-in in the opened tab.
4. Re-open the popup → **Signed in as …** and **Open dashboard**.

Details: `docs/features/extension-auth.md`. Optional build env: `VITE_WEB_APP_ORIGIN`, `VITE_API_BASE_URL`.

## Space-triggered extraction

Set `ANYAPI_API_KEY` in `apps/api/.env`; it is used only by the API worker. Apply migrations through `019_space_item_extractions.sql` before adding URLs to a Space. The API background worker handles queued extraction with retries. Per-Space item results are available from `GET /api/v1/spaces/{space_id}/extractions`; request a refresh with `POST /api/v1/spaces/{space_id}/items/{item_id}/extraction/refresh`.

## Documentation rule

When implementing or changing a feature, update the relevant docs in the same change (`docs/`, README links, schema/API notes). Documentation is part of feature completion.
