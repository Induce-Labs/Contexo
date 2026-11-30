# Category modules

## Purpose

Keep Links, Images, Texts, and PDFs **separated** so a change in one category does not casually break another.

## Ownership

| Concern | Owns it | Must not live in |
|---------|---------|------------------|
| Taxonomy (`CategoryId`, `ContentType`, link sections) | `packages/contracts/src/taxonomy.ts` (+ Python mirror `apps/api/app/services/taxonomy.py`) | Scattered string literals |
| Folder list shell | `components/categories/CategoryWorkspaceShell.tsx` | Platform preview logic |
| Links folders / sources | `components/categories/links/` | Images/Texts/PDF modules |
| Images folders | `components/categories/images/` | Link enrichers |
| Texts folders | `components/categories/texts/` | Upload / image download |
| PDFs folders | `components/categories/pdfs/` | Link platform parsers |
| Item list shell | `components/folder-contents.tsx` | Platform `if` ladders |
| Item card routing | `components/items/ItemCardRouter.tsx` | — |
| Link cards + enrichers | `components/items/links/` | Image/Text cards |
| Image cards | `components/items/images/` | `extracted_text` as link thumb |
| Text cards | `components/items/texts/` | HTTPS thumb heuristics |
| PDF cards | `components/items/pdfs/` | — |
| Field accessors | `lib/item-fields.ts` | Cross-type `extracted_text.startsWith("http")` in cards |
| Post-create General folders | `apps/api/app/services/category_hooks.py` | Growing if/elif in `items.py` |
| Link URL upgrade/dedup | `apps/api/app/services/link_dedup.py` | Generic create path |
| Extension text save | `apps/extension/src/save/save-text.ts` | Image/link modules |
| Extension image save | `apps/extension/src/save/save-image.ts` | Text/link modules |
| Extension link save | `apps/extension/src/save/save-link.ts` | Text/image modules |

## `extracted_text` by `content_type`

| `content_type` | Meaning of `extracted_text` | Reader helper |
|----------------|----------------------------|---------------|
| `text` | Snippet body | `getTextBody` |
| `image` | Optional CDN/file URL (else use `source_url`) | `getImageUrl` |
| `link` | Optional preview / avatar thumbnail URL | `getLinkThumbnail` |
| `pdf` | Unused / reserved | — |

Do **not** treat `extracted_text.startsWith("https://")` as a universal signal across types.

## Modularity checklist (for PRs)

1. Did you add platform/category logic to `folder-contents.tsx`? Move it under `items/{category}/`.
2. Did you add a new Links source section? Update `packages/contracts` **and** `apps/api/app/services/taxonomy.py`.
3. Did you change image display? Only touch `items/images/` (+ `item-fields` if needed).
4. Did you change Texts General behavior? Prefer `category_hooks.py`, not ad-hoc branches in unrelated routes.
5. Extension: put new save payloads in the matching `save-*.ts` module.

## Known limitations

- Dedicated `thumbnail_url` column not yet migrated; helpers encapsulate the overload.
- Extension service worker still routes platform context menus; enrichment for YouTube/IG page capture remains in the worker but **persists** via save modules.
