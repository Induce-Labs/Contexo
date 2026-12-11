# Feature: Object Storage + extension account linking

## Purpose

Complete three Phase 1 foundations: Neon Object Storage SDK wiring, extension-to-account linking, and authorization isolation tests for protected asset routes.

## Behaviour

- FastAPI exposes authenticated uploaded-asset endpoints:
  - `POST /api/v1/assets/upload-url` creates a DB row and returns a presigned PUT URL
  - `GET /api/v1/assets` lists only the authenticated user's assets
  - `GET /api/v1/assets/{asset_id}/download-url` returns a presigned GET URL only for the asset owner
- Object keys are namespaced by authenticated user id (`<user_id>/<uuid>-<safe-filename>`) to reduce cross-user leakage risk.
- Provider OAuth credential payloads are encrypted with AES-256-GCM before upsert to `connected_account_secrets`; decryption is owner-scoped. The API requires server-only `PROVIDER_TOKEN_ENCRYPTION_KEY` when these helpers are used.
- Extension account linking uses Chrome Identity sign-in against the web `/auth/extension` bridge (see `docs/features/extension-auth.md`). The service worker stores the resulting JWT and validates it via `GET /api/v1/me`.
- Save actions in the extension require a signed-in account first.

## Locations

- API routes: `apps/api/app/api/routes/assets.py`
- Storage client helpers: `apps/api/app/core/storage.py`
- API config/env: `apps/api/app/core/config.py`, `apps/api/.env.example`, `.env.example`
- Extension linking UI: `apps/extension/src/popup/Popup.tsx`
- Extension API client: `apps/extension/src/lib/api.ts`
- Authorization tests: `apps/api/tests/test_assets_authorization.py`

## API endpoints

| Method | Path | Auth | Notes |
|--------|------|------|-------|
| POST | `/api/v1/assets/upload-url` | Bearer JWT | Returns presigned upload URL and new asset id |
| GET | `/api/v1/assets` | Bearer JWT | User-scoped asset listing |
| GET | `/api/v1/assets/{asset_id}/download-url` | Bearer JWT | Owner-only presigned download URL |

## Configuration

| Variable | App | Notes |
|----------|-----|-------|
| `NEON_STORAGE_ENDPOINT` | API | Neon Object Storage S3 endpoint |
| `NEON_STORAGE_REGION` | API | Defaults to `aws-ap-southeast-1` |
| `NEON_STORAGE_ACCESS_KEY_ID` | API | Server-only credential |
| `NEON_STORAGE_SECRET_ACCESS_KEY` | API | Server-only credential |
| `NEON_STORAGE_BUCKET` | API | Private bucket name |
| `NEON_STORAGE_PRESIGN_TTL_SECONDS` | API | Presigned URL TTL (`60`-`3600`) |

## Dependencies introduced

- `boto3` (S3-compatible presigned URL generation)
- `pytest` (authorization tests)

## Security notes

- No storage credentials are exposed to the web app or extension.
- Asset access is enforced server-side with ownership checks before presigned URL generation.
- Tests cover unauthenticated access and cross-user access denial for download URLs.
- Extension stores the JWT from Chrome Identity in extension storage after bridge sign-in.

## Known limitations

- RLS is still optional defense-in-depth and remains separate from FastAPI authorization enforcement.
- Asset upload endpoint does not yet verify object existence post-upload.

## Future improvements

- Add object-existence verification and upload completion callbacks.
- Expand authorization test coverage to item/folder/connection routes as those APIs are added.
