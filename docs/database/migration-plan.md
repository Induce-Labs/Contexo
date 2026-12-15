# Database migration plan

**Implementation update, 16 December 2026:** Migrations `032`–`037` have now been applied to the Neon development branch after isolated validation. The production branch remains unchanged. The following is the original staged plan and historical migration analysis. Current implementation and remaining deployment conditions are tracked in [implementation status](implementation-status.md).

This plan is for review only. The live development database contains user data; no migration was applied as part of the audit. **Update, 15 December:** Historical source files for `029`–`031` were found on GitHub, and the development ledger now contains `031`; see the [migration reconciliation](migration-reconciliation-2026-12-15.md) for evidence and remaining uncertainty. The table below is the earlier December 14 snapshot.

## Blocker: reconcile migration history first

The checkout has migration files 001–028. The live `schema_migrations` table has 28 rows, but these do not line up one-to-one with filenames:

| Checked-in file | Live ledger observation |
|---|---|
| 002_add_instagram_source_section.sql | No 002 ledger row; live source-section check does include Instagram. |
| 020_social_platform_extractions.sql | No 020 row; current extraction type check includes social profile/post types. |
| 023_import_jobs.sql | Live ledger has 018_import_jobs; no 023_import_jobs. |
| 025_document_extractions.sql | Live ledger says 023_document_extractions. |
| 026_document_extraction_search.sql | Live ledger says 024_document_extraction_search. |
| 027_backfill_space_documents.sql | Live ledger says 025_backfill_space_documents. |
| 028_image_extractions.sql | Live ledger says 026_image_extractions. |
| No file in checkout | Live ledger has `029_import_suggestions` (live table has 20 rows) and `030_sync_baseline`; both tables have `sync_baselined` columns. Without the migration sources, the exact SQL and provenance of those columns cannot be established from their names alone. |

The migration runner in apps/api/scripts/apply_migration.py identifies a migration solely by filename stem and checks only that string in schema_migrations; it has no checksum or schema-drift check. It may therefore treat a differently named, already applied change as new and rerun it. Many current DDL statements are idempotent, but that is not a substitute for a verified migration history.

Before a schema refactor:

1. Reconcile the recovered `029_import_suggestions`, `030_sync_baseline`, and `031_folder_items_picked` source files with the actual deployment artifact and establish the source history for the alternate ledger names; source availability alone does not prove the bytes executed.
2. Compare every live object with the SQL effects of each migration; do not infer equivalence from table existence alone.
3. Explain the missing 002/020 rows and establish whether those changes were absorbed into baseline/later files.
4. Produce a reconciled migration manifest; do not rewrite historical ledger rows on the live branch without a separately reviewed repair plan.
5. Confirm the development branch is the intended target and take/identify a recoverable Neon restore point before any write migration.

## Staged, additive rollout

### 0. Approval gate

Review and approve target-schema.md, especially result version retention, shared extraction identity, Space-specific enrichment, Auth ID type, and cleanup of orphaned binaries. Decide status/stage vocabularies and whether sync tables are legacy or both active.

### 1. Expand schema

Add the new result/run structures, required keys, checks, and measured indexes without dropping or renaming current tables. Keep reads and writes on the current model. Create a migration compatibility view or dual-write adapter only if needed by the rollout; document the source of truth for each field.

If adding indexes on large live tables, plan online index creation separately from transactions. Test SQL against a disposable branch copied from development before applying it to development.

### 2. Backfill and verify

- Copy current document_extraction_results and non-document item_extractions.data into versioned result records, preserving JSONB exactly.
- Verify per extraction: one intended current result, text consistency, source/item links, status, timestamps, and provider metadata.
- Keep historical item_extraction_jobs and anyapi_requests; do not collapse retries or cost records.
- Reconcile stale status/stage rows using their job and result history. No blanket update based only on status labels.
- If adding owner-aware junction constraints, backfill owner IDs, report mismatches, then add NOT VALID constraints and validate only after a clean report.

### 3. Application cutover

Update extraction creation, worker claim/heartbeat/complete/fail paths, Space progress reads, refresh/retry behavior, document/image/web/social result readers, and search. Make worker writes transactional across the job, extraction current state, result version, and Space view. Keep provider sync and OAuth behavior untouched. Use guarded API versioning or backward-compatible columns while old and new app instances may overlap.

### 4. Observe and retire

Compare old/new reads and counts; verify retry, reuse across Spaces, membership removal, deletion, user isolation, provider import/sync, uploaded assets, and search. Stop legacy writes only after all app versions and workers use the new model. Retain old columns/tables through a defined observation window. Drop/rename only in a separate reviewed migration after backups and a data preservation sign-off.

## Table mapping

| Existing table(s) | Migration direction |
|---|---|
| saved_items, categories, folders, folder_items | Keep as canonical Collection model; add only reviewed constraints. |
| spaces, space_items | Keep; preserve non-destructive membership removal. |
| space_folders | Keep data; optionally rename to space_imported_folders with compatibility path. |
| uploaded_assets | Keep records and object keys; decide cleanup/retention before changing nullability or delete action. |
| item_extractions, item_extraction_items | Keep extraction identity and item sharing; add hash/method dimensions if required. |
| item_extraction_jobs | Expand to explicit run/attempt lifecycle; preserve all rows. |
| item_extractions.data, document_extraction_results | Backfill to versioned extraction_results; dual-read, cut over, then deprecate old payload locations later. |
| space_item_extractions | Keep membership key/progress link; stop copying shared JSON/text; use separate rows for truly contextual analysis. |
| anyapi_requests | Preserve cost/provider audit history. |
| connected_accounts, connected_account_secrets, sync_selections, OAuth tables, notion_webhook_secret | Keep; retain encryption and server-only access guarantees. |
| sync_states | Keep legacy workflow during provider coverage reconciliation. |
| provider_sync_roots, provider_synced_items, provider_sync_jobs | Keep new provider-sync workflow; add indexes/checks after usage review. |
| imported_folders, imported_folder_items, notion_imported_pages, import_jobs | Keep imported trees and job history; preserve provider external IDs/version data. |
| import_suggestions | Preserve 20 live records; recover source migration and code owner before any change. |
| profiles and all app user_id columns | Decide whether to retain TEXT or move to UUID after confirming Auth behavior and planning backfill. |
| schema_migrations | Preserve; reconcile names and introduce checksum/manifest validation for future migrations. |

## Rollback considerations

An additive schema can remain unused if application cutover is rolled back. Keep dual-read compatibility until backfill and new writes are proven. Avoid deleting old JSONB or shortening retention during rollout. For any final destructive cleanup, require a verified backup/restore path, record counts and checksums, and obtain explicit review; never make that cleanup part of the first migration.
