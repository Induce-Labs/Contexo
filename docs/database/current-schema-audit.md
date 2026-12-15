# Current schema audit

**Snapshot:** 2026-12-14, Neon project `Contexo`, development branch `br-long-sun-bijxozpt` (`aws-ap-southeast-1`). This is a read-only audit; no database changes were made.

## Scope and method

Inspected the live PostgreSQL catalog for public tables, columns, defaults, nullability, primary/foreign/unique/check constraints, indexes, triggers, functions, row-level security, policies, grants, and `schema_migrations`. Compared it with `db/migrations/001`–`028`, the migration runner, and SQL use in `apps/api/app`. Ran aggregate-only integrity checks; no row content or credentials were read for this report.

Complete live column types/nullability/defaults are in the [column inventory](column-inventory.md). The full primary/foreign/unique/check constraint, index, and applied-ledger listing is in the [catalog inventory](catalog-inventory.md).

The live database has **31 Contexo tables in `public`** and **9 Neon-managed Auth tables in `neon_auth`** (`account`, `invitation`, `jwks`, `member`, `organization`, `project_config`, `session`, `user`, `verification`). Do not refactor or migrate the managed Auth tables as part of this work.

## Table inventory and live columns

Columns below are the live `public` schema, in ordinal order. `NOT NULL` and defaults are shown where material. The approximate/exact data counts are in [data integrity](data-integrity.md).

| Table | Responsibility and columns |
|---|---|
| `profiles` | App profile keyed by Auth subject. `user_id` PK, `display_name`, `email`, `created_at`, `updated_at`. |
| `categories` | Shared system categories. `id` PK, `name`, `sort_order`, `created_at`. |
| `saved_items` | Canonical Collection item. `id` PK, `user_id`, `category_id` FK, `content_type`, `title`, `source_url`, `source_domain`, `source_section`, `extracted_text`, `metadata` JSONB, `created_at`, `updated_at`, `indexed_text`, `search_vector` tsvector, `activity_at`. |
| `folders` | User Collection folders and hierarchy. `id` PK, `user_id`, `category_id` FK, `parent_folder_id` self-FK, `name`, timestamps, `system_format`. |
| `folder_items` | Collection folder membership. `(folder_id,item_id)` PK, both FKs, `added_at`. |
| `uploaded_assets` | Binary object-store reference. `id` PK, `user_id`, nullable `item_id` FK, `storage_key`, `mime_type`, `byte_size`, `metadata` JSONB, `created_at`. |
| `spaces` | User context container. `id` PK, `user_id`, `name`, `description`, timestamps. |
| `space_items` | Space-to-item membership. `(space_id,item_id)` PK, both FKs, `added_at`. |
| `space_folders` | Space-to-*imported provider folder* membership, not Collection folders. `(space_id,folder_id)` PK, both FKs, `added_at`. |
| `item_extractions` | Reusable per-user/source/type extraction state and non-document payload. `id` PK, `user_id`, `source_key`, nullable `source_url`, `extraction_type`, `status`, `data` JSONB, `extracted_text`, `last_error`, `refreshed_at`, timestamps, `stage`, post/reel/page totals and completed counts, `duration_ms`. |
| `item_extraction_items` | Extraction-to-saved-item association. `(extraction_id,item_id)` PK, both FKs. |
| `item_extraction_jobs` | Durable extraction queue/attempt rows. `id` PK, `extraction_id` FK, `status`, `attempts`, `available_at`, lease token/expiry, `last_error`, timestamps. |
| `space_item_extractions` | Per-membership extraction status/progress and currently duplicated result fields. `(space_id,item_id)` PK, composite FK to `space_items`, nullable `extraction_id` FK, `status`, `data` JSONB, `extracted_text`, `last_error`, `extracted_at`, `updated_at`, `stage`, post/reel/page progress, `duration_ms`. |
| `document_extraction_results` | Normalized document payload. `extraction_id` PK/FK, `filename`, `mime_type`, `data` JSONB, timestamps. |
| `anyapi_requests` | Provider-call/cost ledger. `id` PK, nullable `extraction_id` FK, `sku`, `provider`, `cost_usd`, `succeeded`, `created_at`. |
| `connected_accounts` | User/provider account state. `id` PK, `user_id`, `provider`, `provider_account_id`, `status`, `display_name`, `metadata` JSONB, connection/update/disconnect timestamps. |
| `connected_account_secrets` | Encrypted credential payload, keyed by connected account. `connected_account_id` PK/FK, `encrypted_payload`, `updated_at`. |
| `sync_selections` | User-selected provider resources. `id` PK, `connected_account_id` FK, `external_id`, `external_path`, `resource_type`, `metadata` JSONB, `created_at`. |
| `sync_states` | Legacy provider object-to-item mapping/state. `id` PK, `connected_account_id` FK, nullable `selection_id` and `item_id` FKs, `external_id`, `external_version`, `status`, `last_synced_at`, `metadata` JSONB. |
| `provider_sync_roots` | Newer provider sync root/cursor/subscription state. `id` PK, `connected_account_id` FK, `root_external_id`, cursor/subscription fields, sync/status/error fields, timestamps. |
| `provider_synced_items` | Newer root-scoped external item mapping and removal/recovery metadata. `(root_id,external_id)` PK, nullable `item_id` FK, parent/version/modified/removal fields. |
| `provider_sync_jobs` | Leased provider-sync jobs. `id` PK, `connected_account_id`, `root_id` composite FK, `status`, `attempts`, `available_at`, lease fields, error, timestamps. |
| `imported_folders` | External Drive/Notion folder or database identity. `id` PK, `user_id`, `provider`, `external_id`, `name`, `sync_baselined` (boolean, default false), timestamps. |
| `imported_folder_items` | Imported folder membership. `(folder_id,item_id)` PK, both FKs. |
| `notion_imported_pages` | Notion page extension of a saved item. `item_id` PK/FK, `user_id`, `notion_id`, nullable `parent_item_id` FK, `blocks` and `properties` JSONB, `warning`, `source_version`, `sync_baselined` (boolean, default false). |
| `import_jobs` | Provider import job payload/progress. `id` PK, `user_id`, `provider`, `status`, `payload` and `progress` JSONB, `cancel_requested`, timestamps. |
| `import_suggestions` | New/updated provider item decisions with pending/imported/ignored states. `id` PK, `user_id`, provider/change/external identity/kind/title, nullable imported-folder/parent-item/item FKs, source version/status, timestamps. No matching migration or application reference was found in this checkout. |
| `provider_oauth_states` | Short-lived provider OAuth state. `state_hash` PK, `user_id`, `provider`, encrypted payload, timestamps/expiry. |
| `notion_oauth_states` | Short-lived Notion OAuth state. `state_hash` PK, `user_id`, `expires_at`. |
| `notion_webhook_secret` | Encrypted singleton Notion webhook secret. Boolean `id` PK constrained true, `encrypted_payload`, `created_at`. |
| `schema_migrations` | Applied migration-name ledger. `version` PK, `applied_at`. |

## Responsibilities and application dependencies

- `saved_items` is the canonical saved object. `folder_items`, `space_items`, `imported_folder_items`, and provider mapping tables point to it instead of copying the saved item row.
- `spaces.py` validates ownership in the API, creates/reuses a user/source/type extraction, links it through `item_extraction_items`, and creates a progress row for extractable Space items. Removing membership deletes the Space progress row and membership; it leaves the reusable extraction and Collection item.
- `extraction_worker.py` claims `item_extraction_jobs`, updates both global and per-Space progress, stores webpage/social/image payloads in `item_extractions.data`, and stores document payloads in `document_extraction_results.data`. It also records provider calls in `anyapi_requests`.
- `items.py`, `folders.py`, and category hooks implement Collection ownership, folder membership, built-in General folders, and category behavior.
- `connections.py`, OAuth services, `provider_resources.py`, `sync_queue.py`, and `sync_worker.py` use account/secret/selection/legacy-state and provider-sync tables. `cloud_imports.py`, `notion.py`, `import_jobs.py`, and `imported_folders.py` handle imported trees and import-job state.
- The API uses `psycopg` SQL rather than an ORM. Auth verifies Neon JWTs in `core/auth.py`; `core/authorization.py` compares row ownership with the verified subject. These are the current isolation controls.

## Constraints, deletion, and indexing

The live schema has **34 foreign keys** and the expected primary/unique keys for the major many-to-many relationships. Important delete behavior:

- Collection item deletion cascades folder, Space, imported-folder membership, extraction-item mapping, and Notion-page rows. Uploaded asset and provider/sync mappings use `SET NULL` for the item reference; cost records also survive extraction deletion with a null extraction ID.
- Space deletion cascades Space membership, Space progress, and Space/imported-folder association. Removing one Space membership cascades its progress row but not the saved item or reusable extraction.
- Connected-account deletion cascades secrets, selections, sync state, provider roots, and provider jobs.
- Folder deletion cascades Collection folder membership and subfolders; imported-folder deletion cascades imported-folder membership, suggestions, and Space/imported-folder links.

There are no custom public triggers or application SQL functions. `pgcrypto` contributes extension-owned functions. The database has no app-defined enums; lifecycle fields are text with uneven check constraints. All 31 public tables have RLS disabled, `pg_policies` returns no policies, and no non-owner grants were returned by the role-grant inspection. The API currently owns and enforces access; the database does not enforce tenant isolation independently.

Existing indexes broadly cover main browse/search patterns. Review these candidates against real query plans before adding anything: FK columns lacking a full child-side index include `anyapi_requests.extraction_id`, `item_extraction_jobs.extraction_id`, `space_item_extractions.extraction_id`, `sync_states.selection_id`, and some `import_suggestions` references; `provider_sync_jobs` has partial status indexes but no general index for all historical rows under its composite root FK. Two likely redundant indexes are `connected_accounts_user_provider_idx` (left-prefix of its unique three-column index) and `sync_selections_account_idx` (left-prefix of its unique account/external-id index).

## Findings that affect the target design

1. **Extraction data is duplicated at the Space layer.** In the live snapshot, all 12 populated `space_item_extractions.data` values equal the linked global `item_extractions.data`; all 7 populated extracted-text values equal the global value. This is reusable extraction, not Space-specific analysis. Documents instead use `document_extraction_results`, while other types use `item_extractions.data`.
2. **Extraction status is spread over three records.** `item_extractions` is the reusable result/current status, `item_extraction_jobs` is queue state, and `space_item_extractions` repeats status/progress. The live data includes one dead job linked to a completed extraction, two completed Space rows with `stage='queued'`, and one failed Space row with `stage='running_ocr'`. These are stale-state anomalies, not data to auto-correct during an audit.
3. **Two sync mappings overlap in purpose.** `sync_states` is still read/written by current legacy/cloud-provider code; `provider_sync_roots` and `provider_synced_items` are used by the newer native sync workflow. Keep both until migration and provider coverage are proven; do not merge based on names.
4. **`space_folders` is narrowly an imported-folder join.** Its FK points to `imported_folders`, not Collection `folders`; the table name obscures that boundary.
5. **Database-only import baseline additions.** The live `import_suggestions` table has 20 rows, and `imported_folders.sync_baselined` plus `notion_imported_pages.sync_baselined` are present, but this checkout has neither a migration file nor code reference for these objects. Preserve them and recover their provenance before any deprecation decision.
6. **Migration history is not reproducible from this checkout.** See [migration plan](migration-plan.md). The ledger contains names different from several checked-in migration filenames, plus DB-only `029_import_suggestions` and `030_sync_baseline` entries.
7. **No owner foreign keys or RLS.** `user_id` is `TEXT` throughout app-owned tables even though `neon_auth.user.id` is UUID. Cross-user containment is checked by the API; structural FKs do not bind those records to an Auth owner.
8. **Extraction rows can outlive their last item link.** Deleting a saved item cascades its `item_extraction_items` link, but does not cascade to the shared extraction. No zero-link extraction existed at audit time; a cleanup/retention policy is still needed for future deletion paths.
9. **Nullable connected provider identity weakens uniqueness.** PostgreSQL's current unique key includes nullable `provider_account_id`; multiple rows with NULL are allowed. Confirm whether that is intentional for providers that do not return a stable account ID.
10. **Auth-user deletion has no database cascade.** Since app tables use unreferenced TEXT user IDs, deleting a Neon Auth user does not automatically delete or block their Contexo rows. Define an explicit account-deletion/retention workflow before claiming full lifecycle cleanup.

## Limits

This is a development-branch snapshot, not a production comparison. Aggregate checks are exact for the rows checked at audit time; optimizer table statistics are approximate. Provider sync root/item/job tables were empty in this snapshot, so their lifecycle and deletion behavior are mostly verified from schema and code, not populated data. No migration, application test, or write query was run.
