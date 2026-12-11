# Feature: Authorization and data isolation

## Purpose

Define and enforce per-user ownership for all Contexo resources so FastAPI remains the authoritative authorization layer (RLS deferred).

## Ownership model

| Resource | Ownership key | Rules |
|----------|---------------|-------|
| `profiles` | `user_id` | User may only read/update own profile |
| `saved_items` | `user_id` | Read/update/delete only for owner |
| `folders` | `user_id` | Read/update/delete only for owner |
| `folder_items` | via folder + item ownership | Both folder and item must belong to requester |
| `uploaded_assets` | `user_id` | List/download only for owner; object keys namespaced by user id |
| Search | `saved_items.user_id` | Query always includes authenticated user filter |
| `connected_accounts` | `user_id` | Metadata readable by owner; secrets never returned |
| `connected_account_secrets` | via connection ownership | Server-only; never exposed to clients |
| `sync_selections` / `sync_states` | via connection ownership | Sync only when connection status is `connected` and external id is selected |

Identity always comes from verified Neon Auth JWT (`sub`/`id`). Client-supplied user IDs are ignored.

## Behaviour

- Unauthenticated requests to protected routes return `401 unauthorized`
- Cross-user ID guessing returns `403 forbidden` (or `404` when the row is absent)
- `GET /api/v1/search` is always scoped to the authenticated user
- `GET /api/v1/recents` is scoped to the authenticated user and ordered by user activity time
- Connection responses never include tokens/secrets
- `POST /api/v1/connections/{id}/disconnect` sets status to `disconnected` and blocks future sync while preserving already-synced items
- Provider scopes are least-privilege and documented in `PROVIDER_SCOPES`

## Locations

- Authorization helpers: `apps/api/app/core/authorization.py`
- Services: `apps/api/app/services/items.py`, `folders.py`, `connections.py`
- Routes: `apps/api/app/api/routes/items.py`, `folders.py`, `connections.py`, `assets.py`
- Tests: `apps/api/tests/test_authorization_*.py`, `test_connection_authz_rules.py`, `test_assets_authorization.py`

## API endpoints (authz-protected)

| Method | Path | Auth | Notes |
|--------|------|------|-------|
| GET | `/api/v1/items` | Bearer | Owner-scoped list |
| GET | `/api/v1/items/{id}` | Bearer | Owner-only |
| DELETE | `/api/v1/items/{id}` | Bearer | Owner-only |
| GET | `/api/v1/search?q=` | Bearer | Owner-scoped FTS |
| GET | `/api/v1/recents` | Bearer | Owner-scoped activity list |
| GET | `/api/v1/folders` | Bearer | Owner-scoped list |
| GET | `/api/v1/folders/{id}` | Bearer | Owner-only |
| POST | `/api/v1/folders/{id}/items` | Bearer | Requires ownership of folder and item |
| DELETE | `/api/v1/folders/{id}` | Bearer | Owner-only |
| GET | `/api/v1/connections` | Bearer | Metadata only |
| GET | `/api/v1/connections/{id}` | Bearer | Metadata only |
| POST | `/api/v1/connections/{id}/disconnect` | Bearer | Stops sync; keeps content |
| GET | `/api/v1/connections/{id}/selections` | Bearer | Owner-only selections |

## Assumptions

- Phase 1 has no shared/multi-user resources
- RLS is not enabled; FastAPI ownership checks are mandatory for every protected query path
- Full capture/create APIs for items/folders may expand later; ownership helpers must be reused

## Security notes

- Secrets stay in env / secret managers; `.env*` ignored except examples
- Logging redacts token/secret keys via structlog processor
- Production errors return generic messages; details stay in server logs

## Known limitations

- Item/folder **create** product APIs are still incomplete (authz layer is ready)
- Provider OAuth connect flows are not fully productized yet; scope policy and disconnect/sync guards are in place
- Custom SMTP / email verification policy remain separate production-auth tasks
