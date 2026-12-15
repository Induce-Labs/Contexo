# Proposed target schema

**Phase 2 update:** This preliminary document is superseded by the detailed [Phase 2 target architecture](phase-2-target-architecture.md), [table mapping and rollout design](phase-2-mapping-and-rollout.md), and [before-and-after diagrams](phase-2-er-diagrams.md).

This is a design proposal from the read-only audit, not an approved migration. Preserve all current behavior and data. The main goal is to make saved content, reusable extraction, processing jobs, Space membership, and Space-only analysis separate concepts.

## Design decisions

1. Keep **saved_items** as the canonical Collection record. Keep original asset bytes in object storage and their references in **uploaded_assets**.
2. Keep Collection folders, imported provider folders, and Spaces as separate domains. A provider folder is not a user-created Collection folder.
3. Keep one reusable extraction per owner/source/content-type/extraction-method identity. Continue linking multiple saved items to a shared extraction where safe.
4. Separate extraction identity/current state, processing attempts, and result versions. A job is not a result.
5. Store a normalized JSONB result once per extraction version. Keep stable searchable/queryable data in columns; retain provider-specific detail in JSONB.
6. Make Space progress a view of the shared extraction/job state. Store only genuinely Space-scoped analysis or overrides on the Space association.
7. Preserve integration and sync histories until each provider workflow has an explicit migration and verified replacement.
8. Keep RLS disabled only while the API remains the sole data plane. If browser/mobile clients get direct database access, first add a trusted per-request identity mechanism and tested policies; owner-role API connections bypass ordinary RLS.

## Proposed extraction boundary

The logical target, with names to be finalized during design review:

- **extractions (MODIFY item_extractions):** reusable source identity and latest/current outcome. Suggested fields: UUID, user_id, source_key, nullable source URL, extraction type, method/provider/model, input content hash, current status/stage, created/updated/refreshed timestamps. Unique key should include every dimension that changes the result, such as owner + source/hash + type + method/version.
- **extraction_items (KEEP item_extraction_items):** many-to-many mapping between an extraction identity and Collection items.
- **extraction_jobs (MODIFY item_extraction_jobs):** durable work queue and attempts with status, attempts, availability, lease, error code, and idempotency. Enforce one active attempt per extraction where the worker contract requires it. Keep historical job attempts for diagnosis.
- **extraction_results (REPLACE document_extraction_results plus inline item_extractions.data):** one result per completed run/version, with normalized data JSONB, plain extracted text or searchable projection, filename/MIME where applicable, engine/provider metadata, input hash, and timestamps. Preserve previous versions until retention policy is agreed.
- **space_item_extractions (MODIFY):** keep the membership key and a reference to the shared extraction, but derive general progress/status/result from the global extraction/job. Remove duplicate shared data and extracted_text only after backfill and code cutover. Add a separate space_item_enrichments record only when analysis is specific to a Space's context; that JSONB must not copy the shared extraction document.
- **anyapi_requests (KEEP):** cost and provider-call ledger. Consider recording a stable request/run ID and normalized outcome code without persisting secrets or unnecessary provider payloads.

This model still supports the current Space progress UI: each Space item joins its association to one reusable extraction and the latest job state. It also supports a future Space-specific analysis without duplicating the source extraction.

## Table-by-table decision

| Current table | Decision | Target role |
|---|---|---|
| profiles | MODIFY | App profile. Decide whether to retain text Auth IDs or convert to UUID in a compatibility migration; do not alter Neon-managed Auth tables. |
| categories | KEEP | Shared category definitions. |
| saved_items | KEEP | Canonical Collection item; preserve typed filter/sort fields and search projection. |
| folders | KEEP | Collection folder hierarchy. Add stronger owner/category structural constraints only if needed after compatibility analysis. |
| folder_items | KEEP | Collection item-to-folder association. |
| uploaded_assets | MODIFY | Keep object reference; clarify one-to-many vs one-primary-asset semantics, item-delete cleanup, and retention of null item_id assets. |
| spaces | KEEP | First-class context scope. |
| space_items | KEEP | Space membership; preserve item ownership and non-destructive removal. |
| space_folders | MODIFY | Keep the imported-folder association; rename logically to space_imported_folders behind a compatibility step if API ergonomics justify it. |
| item_extractions | MODIFY | Reusable extraction identity/current state. Separate history/results from mutable current state. |
| item_extraction_items | KEEP | Reusable extraction to saved-item association. |
| item_extraction_jobs | MODIFY | Queue/run model with explicit attempt history and active-job invariants. |
| space_item_extractions | MODIFY | Per-Space association and optional scoped state; remove duplicated reusable result payload after cutover. |
| document_extraction_results | REPLACE | Migrate into a format-neutral, versioned extraction_results store; maintain a compatibility read path during rollout. |
| anyapi_requests | KEEP | Provider cost/audit ledger. |
| connected_accounts | KEEP | Provider identity/status. Keep provider-account uniqueness semantics explicit for nullable account IDs. |
| connected_account_secrets | KEEP | Server-only encrypted credentials; never expose through API responses. |
| sync_selections | KEEP | User-selected provider resources. |
| sync_states | KEEP | Legacy sync/import mapping until old workflows are retired and data is reconciled. |
| provider_sync_roots | KEEP | Newer provider-root cursor and subscription state. |
| provider_synced_items | KEEP | Newer root-scoped item mappings and recoverable-removal state. |
| provider_sync_jobs | KEEP | Leased provider sync queue. Add full FK support indexes only when query/volume review warrants them. |
| imported_folders | KEEP | Provider folder/database identity, separate from Collection folders. |
| imported_folder_items | KEEP | Provider folder membership to local saved item. |
| notion_imported_pages | KEEP | Notion-specific blocks/properties attached to a canonical item. Clarify version/history expectations before changing JSONB storage. |
| import_jobs | MODIFY | Keep job payload/progress and history; add an explicit status constraint/transition contract after enumerating all existing values. |
| import_suggestions | KEEP (provisional) | Preserve pending provider change decisions. Recover its missing migration and feature owner before changing it. |
| provider_oauth_states | KEEP | Short-lived, user/provider-bound OAuth state. |
| notion_oauth_states | KEEP | Short-lived Notion OAuth state. Evaluate merging only if provider-specific lifecycle remains identical. |
| notion_webhook_secret | KEEP | Encrypted singleton secret with server-only access. |
| schema_migrations | MODIFY | Keep ledger; reconcile live names and add immutable migration identity/checksum discipline in the migration process. |

No table is recommended for immediate deletion. Similar names in sync/extraction domains have distinct current consumers or unresolved provenance.

## Ownership and relational integrity

Current ownership is carried in user_id TEXT, checked by FastAPI against the verified JWT subject. No public table FK points at neon_auth.user.id; the latter is UUID. For this design, retain the current key type until the team chooses a safe identity migration. Add composite owner constraints to membership tables only if the extra owner column and dual-FK pattern is accepted; otherwise maintain application validation and add cross-owner integrity checks.

Avoid blindly adding foreign keys to managed Auth tables. If an Auth-user FK is desired, first verify Neon Auth lifecycle guarantees, supported cross-schema ownership, user-deletion expectations, and rollback behavior.

## Index and constraint strategy

- Preserve current Collection, Space, and provider access-pattern indexes unless query plans show a change is safe.
- Validate missing child-side FK indexes against actual delete/update paths and table growth; do not add every possible index to a small live database.
- Add checks for job attempts/leases, import job statuses, and nonnegative/bounded progress only after inventorying legitimate status/stage values and cleaning stale state through an explicit reviewed migration.
- Keep JSONB flexible for provider payloads/results; add JSONB GIN or expression indexes only for measured containment/query needs.
- Keep full-text search indexed separately from raw JSONB where that improves relevance and avoids indexing provider keys/structural noise.
