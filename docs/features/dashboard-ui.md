# Feature: Dashboard UI (Phase 1 visual shell)

## Purpose

Present Contexo’s authenticated web dashboard as a content library and connected-sources workspace, matching the approved Phase 1 Categories and category-detail mockups.

## Behaviour

- Shell: full-viewport layout (no outer padded canvas), left sidebar (`/logo-mark.png` + Workspace nav), top search/header actions
- Sidebar sections only: **Categories**, **Recents**, **Connections** (active = black pill)
- Categories landing: four predefined pastel notched cards (name, count, previews, open action)
- Category detail: Back + breadcrumbs, Grid/List toggle, Folders panel (Links shows LinkedIn/YouTube/X/Instagram/Websites/Others as system folders)
- Clicking a saved item opens its original source URL (no in-app details panel)
- Folder item grids show **3 equal cards per row** on large screens (wraps to the next row); image previews are CSS-scaled landscape tiles — **Download** saves/opens the original `source_url`
- The header **My profile** control shows the signed-in name and email, plus sign out.
- Header theme toggle switches light/dark (see [dark-mode.md](./dark-mode.md))
- Recents loads the signed-in user's recent saves/imports from FastAPI, displays category and activity time, opens the source, and can add an item to a category folder.
- Recents uses explicit user activity time; background-discovered items without `activity_at` are excluded and background updates do not move existing items to the top.

## High-level implementation

| Area | Location |
|------|----------|
| Shell / header / sidebar | `apps/web/src/components/dashboard-shell.tsx`, `dashboard-header.tsx`, `sidebar*.tsx` |
| Category cards | `apps/web/src/components/category-card.tsx` |
| Category workspace | `apps/web/src/components/category-workspace.tsx` |
| Recents | `apps/web/src/components/recents-workspace.tsx`, `apps/api/app/api/routes/items.py` (`GET /api/v1/recents`) |
| Tokens / notch CSS | `apps/web/src/app/globals.css` |
| Category copy / demo data | `apps/web/src/lib/categories.ts` |

## Architecture decisions

- Visual language follows the attached mockups (black active states, soft pastels, notched cards) rather than the earlier green accent in `design.md`
- Palette (light): page `#F6F4F3`, sidebar `#F7F5F4`, Links `#F5E4CD`, Images `#CEE0FA`, Texts `#E3E4EA`, PDFs `#E6E0FB`; Categories content sits on a white rounded panel
- Palette (dark): sidebar `#0A0A0A`, dashboard `#171717` (see [dark-mode.md](./dark-mode.md))
- Live folder/item APIs drive the workspace when authenticated data exists; selected empty category views may still show demo content.

## API / schema / config

No new endpoints, schema changes, or environment variables.

## Dependencies

None new (Next.js, React, Tailwind 4, Geist).

## Security notes

- Dashboard remains behind Neon Auth session middleware
- Header search updates `/search` as you type and calls the owner-scoped search API. See [search.md](./search.md).
- Theme preference is client-only (`localStorage`); no secrets

## Known limitations

- Notifications control remains a visual placeholder
- Search is keyword full-text search, not a command palette
- Demo folder/item rows appear when the API returns no data

## Future improvements

- Replace demo seeds with empty states once capture/sync populate real data
- Wire search and notifications
- Refine mobile layout against design QA
