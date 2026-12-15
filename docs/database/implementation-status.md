# Database refactor implementation status

**Updated:** 16 December 2026  
**Scope:** Repository implementation, isolated Neon validation, and the approved development-branch rollout. The production branch was not changed.

## Implemented in the repository

Forward migrations `032_owner_identity` through `037_initial_content_versions` establish the first refactor slice.

- `app_users` maps Neon Auth subjects to internal UUID owner IDs. User-owned records retain the existing Auth subject columns during the compatibility period and gain owner-scoped foreign keys.
- `content_versions`, finalized `input_manifests`, and `input_objects` identify exact upload bytes. Existing rows were backfilled as `legacy_unverified` because their historical inputs cannot be proven.
- Uploaded files received by the API are written under owner-scoped SHA-256 content-addressed keys. The API creates a verified manifest and version in the same database transaction as the asset reference. Before local extraction, the worker checks the downloaded object key, bucket, MIME type, size, and SHA-256 against that manifest. A mismatch fails closed.
- `item_extraction_items` binds an extraction identity to a specific saved item and content version. Jobs now require non-null binding, item, and version references. Attempts, provider execution evidence, and immutable extraction results remain distinct records.
- Reuse is owner-scoped and requires a verified input fingerprint plus a recipe key. Recipe keys hash the extraction type, provider, method, configuration, limits, and relevant runtime/model versions. An unknown runtime version keeps reuse disabled while still allowing an exact uploaded input and result to be marked verified.
- Cross-item result selection is guarded by matching owner, verified manifests, input fingerprints, and reusable recipe identity. Provider-fetched extraction remains `provider_unverified`, records request/response evidence, and is never reusable.
- Space rows retain membership-specific status and result selection without copying globally reusable JSON payloads. `follow_latest` can keep the most recent successful result when a refresh fails, while pinned selections stay independent per Space.
- Migration 036 clears the exact payload copies in the legacy `item_extractions` and `document_extraction_results` rows after checking their canonical `extraction_results` copies. Divergent or unmatched legacy values would be retained. The old document table remains with nullable payloads during the compatibility window.
- Migration 037 keeps the existing saved-item version trigger and adds a transaction-local upload exception. Every newly saved item receives a `legacy_unverified` initial version. Uploads skip that intermediate version and create a verified version from the exact request bytes.
- Migrations add RLS and restricted `contexo_api` / `contexo_worker` roles. The API sets a transaction-local subject only after JWT verification. Queue workers use their own connection and must set a verified owner context before tenant-scoped work.
- Historical migration source files `029`–`031` were recovered and are present locally. Their source hashes are recorded separately from unknown historical execution hashes. No claim is made that those exact bytes were executed on the development branch.

## Migration and database verification

The full `032`–`035` chain applied on an isolated copy of the December 15 development backup. A corrected final `035` migration delta was then applied on that isolated replay, including the verified-upload finalization function, immutable-manifest transition, and non-null job-input columns. Migrations 036 and 037 were tested against that isolated replay. The complete current migration files through 037 were then applied to the development branch after comparing its ledger and baseline counts with the saved backup point. Production was not changed.

Observed checks on the isolated replay before synthetic test rows were added:

- 183 saved items and 183 legacy-unverified content versions were preserved.
- 44 extraction jobs had complete exact input bindings.
- 34 historical extraction results remained `legacy_unverified`.
- The development database now has zero payload copies left in `item_extractions.data`, `item_extractions.extracted_text`, `document_extraction_results.data`, and `space_item_extractions` payload fields. The canonical 34 legacy results remain present.
- No owner-bearing table in the RLS inventory was left without row-level security.
- No extraction head pointed at a missing result.
- A verified upload manifest and verified result were accepted by the controlled operations.
- A verified extraction could be selected by a second saved item with the same owner, manifest fingerprint, and reusable recipe.
- Under `contexo_api`, one test subject saw its 117 saved items and saw zero rows for a known item owned by another subject.

After applying the migrations to development, the baseline checks reported 183 saved items, 183 legacy-unverified versions, 44 fully bound jobs, 34 legacy-unverified results, no legacy or Space payload copies, no incomplete job bindings, and no owner-bearing tables missing RLS. The restricted API-role isolation check reported 117 visible owner rows and zero visibility for the known foreign-owned row. Temporary role membership used for the test was revoked.

The latest migration file has not been replayed from a brand-new isolated branch as one uninterrupted chain. Neon branch creation reported the project branch limit, so the final SQL delta was applied and tested on the already-created isolated replay. No existing branch was deleted to make room.

## Deployment blockers and safety

1. The migration-history reconciliation is still provisional. Recovered source and observed schema effects establish a useful baseline, while exact execution provenance for historical migrations remains unknown.
2. Neon-created restricted roles do not yet have separately provisioned credentials. Keep `RLS_ENABLED=false` until `DATABASE_API_URL` and `DATABASE_WORKER_URL` use distinct restricted Neon login roles. Do not point either variable at the database-owner connection. RLS alone is not protection against arbitrary SQL executed with a broadly privileged credential.
3. The development schema has received `032`–`037`, but the running app must remain on `RLS_ENABLED=false` until `DATABASE_API_URL` and `DATABASE_WORKER_URL` use separately provisioned restricted Neon login roles. Production must be handled in a separately reviewed deployment.
4. The older December 14 audit files are snapshots. Use [baseline evidence](baseline-evidence-2026-12-15.md) and [migration reconciliation](migration-reconciliation-2026-12-15.md) for the later historical observations.

## Recovery strategy

- These migrations do not drop or rename application tables. If application behavior regresses, roll back the application code while keeping the expanded schema in place, then ship a forward fix.
- Migration 036 clears only payloads that exactly match canonical `extraction_results`. The canonical JSON and extraction metadata remain. Legacy payload columns can be repopulated from their matching canonical result rows if a temporary compatibility path is required. Unmatched or divergent rows are left intact by the migration.
- Do not roll back ownership/provenance constraints while writes continue. If a migration-level recovery is required, restore the development backup only after comparing writes since the backup, or apply a reviewed forward repair. Restoring a branch snapshot would discard writes after its parent LSN.
- Production has not been changed and requires its own backup, migration test, role provisioning, and reviewed rollout.

## Application verification

The API suite passes with **114 passed and 2 skipped**. One existing Starlette/httpx deprecation warning remains. The new upload tests cover manifest creation and worker-side byte verification, including fail-closed behavior on a digest mismatch.

No chunking, embedding generation, retrieval worker, or MCP server was added. `content_versions` and `extraction_results` provide the source relationships for a future chunk/index migration.
