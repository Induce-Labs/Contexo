# Contexo architecture overview

**Scope:** Phase 1 of V1  
**Status:** Foundation scaffolded

## Purpose

Contexo is a personal information collection space. Users capture content from the web, organise it by content format and folders, connect selected cloud apps, and search across their space.

## Boundaries

| Area | Location | Responsibility |
|------|----------|----------------|
| Web dashboard | `apps/web` | Next.js App Router UI, layouts, client state, Neon Auth browser session |
| API | `apps/api` | FastAPI modular monolith: authz, data access, extraction, sync, storage |
| Browser extension | `apps/extension` | Manifest V3 capture UI (Vite + CRXJS); calls FastAPI only |
| Shared contracts | `packages/contracts` | Shared response/request types + category taxonomy (no backend internals) |
| Category modules | See [architecture/category-modules.md](./architecture/category-modules.md) | Links / Images / Texts / PDFs separation so changes stay isolated |
| Schema | `db/migrations` | Version-controlled PostgreSQL SQL migrations |
| Docs | `docs/` | Architecture, setup, schema, API, and feature docs |

Product logic must not be duplicated in Next.js route handlers or the extension. The FastAPI backend is the authoritative layer for authorization and business rules.

## Request flow (current foundation)

1. Browser / extension → FastAPI (`/api/v1/...`)
2. Web app uses `NEXT_PUBLIC_API_BASE_URL` (public base URL only)
3. Health check: `GET /api/v1/health`

Authentication: Next.js holds the Neon Auth cookie session; FastAPI verifies short-lived EdDSA JWTs (`Authorization: Bearer`) via JWKS. Identity for ownership is always `sub`/`id` from verified claims.

## Stack decisions

- Frontend: Next.js + React + TypeScript
- Backend: FastAPI + Python
- Extension: React + TypeScript + Vite + CRXJS (Chrome MV3)
- Database: Neon PostgreSQL (to be provisioned)
- Auth: Neon Auth / Managed Better Auth (to be provisioned)
- Storage: Neon Object Storage (region must be confirmed)
- Search: PostgreSQL full-text search on `saved_items.search_vector`, owner-filtered in FastAPI

## Dashboard IA

Sidebar sections only: **Categories**, **Recents**, **Connections**. See `design.md`, `docs/features/dashboard-ui.md`, and the Phase 1 PRD.

## Known limitations

- Phase 1 core schema is applied on the Neon `development` branch
- Extension capture (page/selection) is implemented against FastAPI item create; provider sync APIs are not implemented yet
- Extension signs in via web tab `/auth/extension` JWT handoff; dashboard opens from the same cookie session
- Authorization model documented in docs/features/authorization.md; FastAPI enforces ownership on protected item/folder/search/connection/asset routes; RLS deferred

## Future improvements

- JWT/session verification middleware on FastAPI
- Item/folder/search/connection routers and services
- Content extraction and FTS indexing pipeline
