# Contexo V1 Phase 1 — database schema

This page records the initial schema decisions and is a historical Phase 1 reference. For the observed live baseline, see [the database audit](database/current-schema-audit.md) and [the live catalog inventory](database/catalog-inventory.md). For the forward-refactor implementation, migration and RLS status, isolated validation, and deployment blockers, see [database refactor implementation status](database/implementation-status.md). The audit snapshots remain historical evidence and do not describe the migrations currently present in the working tree.

For uploads, migrations `009_uploaded_file_type` and `010_system_format_folders` add the `file` saved-item type and protected `folders.system_format` identifiers. Upload metadata and private object keys are stored in `uploaded_assets`; existing PDFs retain their IDs and folder references. See [uploads](features/uploads.md).

**Project:** Contexo (`restless-bonus-60434246`)  
**Region:** `aws-ap-southeast-1` (Singapore; Object Storage supported)  
**Dev branch:** `development` (`br-long-sun-bijxozpt`)  
**Migrations:** `db/migrations/` (source of truth)

## Purpose

Store each user’s saved items once, organise them via folders (references), support Recents/search, and track connected-app sync selections — without modifying Neon-managed `neon_auth` tables.

## Inspected baseline (before Contexo migrations)

Existing managed schema only:

- `neon_auth.user` (and related Managed Auth tables)
- `neon_auth.user.id` type on this project: **UUID** (not text). Application ownership columns store this id as **TEXT** (`user_id`) so we follow the PRD “string ownership key” rule while remaining compatible with UUID string forms.

## Design decisions

| Decision | Choice |
|----------|--------|
| Schema style | Hybrid: typed columns for filters/sorts/joins; `JSONB` for flexible metadata |
| Ownership | `user_id TEXT NOT NULL` on all user-owned tables; FastAPI enforces access |
| RLS | **Deferred** for Phase 1. FastAPI is the authoritative authorization layer. Revisit RLS only with a non-owner DB role + trusted per-request identity |
| Categories | Seeded system rows: `links`, `images`, `texts`, `pdfs` (provisional until product finalizes) |
| Item identity | One `saved_items` row; folders reference via `folder_items` |
| Full-text search | Generated `tsvector` on `saved_items` + GIN index |
| Provider tokens | Separate `connected_account_secrets` table (server-only access path) |
| Neon Auth tables | Never alter `neon_auth.*` |

## Tables

### `profiles`

App-owned profile keyed to Neon Auth user id.

- `user_id TEXT PRIMARY KEY`
- `display_name TEXT`
- `email TEXT`
- `created_at`, `updated_at TIMESTAMPTZ`

### `categories`

Predefined content-format categories (not user-created).

- `id TEXT PRIMARY KEY`
- `name TEXT NOT NULL`
- `sort_order INT NOT NULL`
- `created_at TIMESTAMPTZ`

### `saved_items`

Canonical saved content (extension captures, uploads, synced items).

- `id UUID PRIMARY KEY`
- `user_id TEXT NOT NULL`
- `category_id TEXT NOT NULL → categories(id)`
- `content_type TEXT NOT NULL` (`link` \| `image` \| `text` \| `pdf`)
- `title TEXT`
- `source_url TEXT`
- `source_domain TEXT`
- `source_section TEXT` (Links: `linkedin`, `youtube`, `x`, `instagram`, `websites`, `others`)
- `extracted_text TEXT` (preview URL, or the saved text snippet)
- `indexed_text TEXT` (page or PDF body text for search; optional)
- `search_vector tsvector` generated from title, source domain, source section, indexed text, and non-URL extracted text
- `metadata JSONB NOT NULL DEFAULT '{}'`
- `created_at`, `updated_at TIMESTAMPTZ`
- `activity_at TIMESTAMPTZ NULL` — user-initiated save/import activity. New user saves set it; background-discovered imports may leave it null and background updates must not change it. Migrations `005_recent_activity` and `006_recent_activity_optional` backfill existing items and allow background imports to stay out of Recents.

### `folders`

User folders/subfolders within a category.

- `id UUID PRIMARY KEY`
- `user_id TEXT NOT NULL`
- `category_id TEXT NOT NULL → categories(id)`
- `parent_folder_id UUID NULL → folders(id) ON DELETE CASCADE`
- `name TEXT NOT NULL`
- `created_at`, `updated_at TIMESTAMPTZ`

### `folder_items`

Many-to-many item references (no item duplication).

- `folder_id UUID → folders(id) ON DELETE CASCADE`
- `item_id UUID → saved_items(id) ON DELETE CASCADE`
- `added_at TIMESTAMPTZ`
- `PRIMARY KEY (folder_id, item_id)`

### `uploaded_assets`

Object-storage pointers for uploaded/captured binaries.

- `id UUID PRIMARY KEY`
- `user_id TEXT NOT NULL`
- `item_id UUID NULL → saved_items(id) ON DELETE SET NULL`
- `storage_key TEXT NOT NULL`
- `mime_type TEXT`
- `byte_size BIGINT`
- `metadata JSONB NOT NULL DEFAULT '{}'`
- `created_at TIMESTAMPTZ`

### Space-level extractions

Migration `018_space_extractions` adds reusable `item_extractions`, extraction jobs, item links, and AnyAPI cost records. `019_space_item_extractions` stores Space-specific status/progress references. Migration `025_document_extractions` enables file-backed jobs with a nullable `source_url`, page progress, duration, and the `document` extraction type. Migration `026_document_extraction_search` indexes the shared JSONB content for full-text search. Migration `027_backfill_space_documents` queues uploaded files already present in Spaces. `028_image_extractions` adds image extraction. Development also records `029`, `030`, and `031`, whose source files are available in a newer GitHub commit but absent from this checkout; see the [migration reconciliation](database/migration-reconciliation-2026-12-15.md).

- `item_extractions` is the canonical extraction/job state for each saved item.
- `document_extraction_results` stores one normalized JSONB document per extraction, shared by every Space containing that item. Original binaries remain in `uploaded_assets` / Neon Object Storage.
- `space_item_extractions` stores each Space association's status and live progress; it does not duplicate document JSONB.
- Full-text search within a Space includes shared JSONB content without duplicating it as a plain-text column or changing Collection save/search indexing.

### `connected_accounts`

OAuth-connected providers (Google Drive, Notion).

- `id UUID PRIMARY KEY`
- `user_id TEXT NOT NULL`
- `provider TEXT NOT NULL`
- `provider_account_id TEXT`
- `status TEXT NOT NULL` (`connected` \| `disconnected` \| `error`)
- `display_name TEXT`
- `metadata JSONB NOT NULL DEFAULT '{}'`
- `connected_at`, `updated_at`, `disconnected_at TIMESTAMPTZ`
- Unique `(user_id, provider, provider_account_id)`

`provider_oauth_states` (migration `007_provider_oauth_state`) stores short-lived, hashed state identifiers bound to a user/provider. Its PKCE verifier and nonce payload is encrypted, expires after ten minutes, and is deleted atomically when the callback consumes it.

### `connected_account_secrets`

Server-only credential storage for connected accounts.

- `connected_account_id UUID PRIMARY KEY → connected_accounts(id) ON DELETE CASCADE`
- `encrypted_payload TEXT NOT NULL` (AES-256-GCM encrypted by the API; never return via API)
- `updated_at TIMESTAMPTZ`

### `sync_selections`

User-chosen folders/files to sync.

- `id UUID PRIMARY KEY`
- `connected_account_id UUID → connected_accounts(id) ON DELETE CASCADE`
- `external_id TEXT NOT NULL`
- `external_path TEXT`
- `resource_type TEXT NOT NULL` (`folder` \| `file`)
- `metadata JSONB NOT NULL DEFAULT '{}'`
- `created_at TIMESTAMPTZ`
- Unique `(connected_account_id, external_id)`

### `sync_states`

Maps external provider objects to Contexo items; supports update/delete sync.

- `id UUID PRIMARY KEY`
- `connected_account_id UUID → connected_accounts(id) ON DELETE CASCADE`
- `selection_id UUID NULL → sync_selections(id) ON DELETE SET NULL`
- `external_id TEXT NOT NULL`
- `item_id UUID NULL → saved_items(id) ON DELETE SET NULL`
- `external_version TEXT`
- `status TEXT NOT NULL`
- `last_synced_at TIMESTAMPTZ`
- `metadata JSONB NOT NULL DEFAULT '{}'`
- Unique `(connected_account_id, external_id)`

## Indexes (Phase 1 query patterns)

- Recents activity: `(user_id, activity_at DESC, created_at DESC)` on `saved_items`
- Category browse: `(user_id, category_id, created_at DESC)` on `saved_items`
- Link source sections: `(user_id, category_id, source_section)` on `saved_items`
- Search: GIN on `saved_items.search_vector`
- Folders: `(user_id, category_id, parent_folder_id)` on `folders`
- Folder membership by item: `(item_id)` on `folder_items`
- Connections: `(user_id, provider)` on `connected_accounts`

No blanket JSONB GIN indexes until a concrete containment query needs them.

## Deletion behaviour

| Event | Behaviour |
|-------|-----------|
| Delete saved item | Cascades `folder_items`; `uploaded_assets.item_id` / `sync_states.item_id` set null |
| Delete folder | Cascades child folders and `folder_items` (items remain) |
| Disconnect provider | Account `status=disconnected`; local provider credentials and outstanding OAuth states are deleted; sync stops; previously synced `saved_items` remain |
| Detectable source deletion | Sync job deletes/marks corresponding `saved_items` when detectable (app logic) |

## Applying migrations

The development ledger and checked-in filenames do not match. **Do not run the migration files in sequence against this database**: the runner checks only filenames, and `020` would replace a newer type constraint. Follow the [migration reconciliation](database/migration-reconciliation-2026-12-15.md) and establish a reviewed baseline first. For an approved future schema migration, use an appropriate development branch and the unpooled connection where configured; review production separately.

## Known limitations

- The live development migration ledger differs from checked-in migration names; see the [current audit](database/current-schema-audit.md) before applying migrations.
- Cross-user authorization tests belong with FastAPI (todo §4), not this migration alone.
- Seed data for EXPLAIN analysis can be added after first capture APIs exist.

## Future improvements

- Optional RLS with a restricted DB role
- App-level encryption helpers for `connected_account_secrets`
- Finalize category list when product confirms
