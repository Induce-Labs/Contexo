# Secrets inventory and handling

## Purpose

Document secret names (not values), where they live, and rotation expectations for Phase 1.

## Inventory (names only)

| Secret / credential | Where used | Storage |
|---------------------|------------|---------|
| `DATABASE_URL` / `DATABASE_URL_UNPOOLED` | FastAPI | `apps/api/.env` / host secret manager |
| `NEON_AUTH_BASE_URL` | Web + API | env (non-secret URL, still environment-specific) |
| `NEON_AUTH_JWKS_URL` | API | env |
| `NEON_AUTH_COOKIE_SECRET` | Web only | `apps/web/.env.local` / Vercel secrets |
| Google OAuth client secret | Neon Auth provider config | Neon Console (never in app env) |
| `NEON_STORAGE_*` access keys | API storage | `apps/api/.env` / host secret manager |
| Connected provider tokens | API DB `connected_account_secrets` | server-only encrypted payload column |
| Neon CLI / MCP credentials | Local tooling | Neon profile / OS credential store |
| Vercel / deploy tokens | CI/CD | platform secret manager |

## Rules

- Never commit `.env`, `.env.local`, or real secrets
- Never prefix secrets with `NEXT_PUBLIC_`
- Extension must not embed OAuth secrets, DB URLs, or storage keys
- Logs redact sensitive keys (`token`, `authorization`, `client_secret`, etc.)
- If a secret is exposed: revoke/rotate immediately and review access logs

## Rotation

1. Generate a new value
2. Update secret manager / Neon / Vercel / API env
3. Redeploy affected services
4. Revoke the old credential
