# Data integrity audit

Read-only checks against development branch br-long-sun-bijxozpt on 2026-12-14. Counts below are exact for the checked tables at query time. No row-level user content is reproduced.

## Snapshot counts

| Domain | Rows |
|---|---:|
| saved_items | 166 |
| folders / folder_items | 16 / 78 |
| uploaded_assets | 60 |
| spaces / space_items / space_item_extractions | 3 / 19 / 18 |
| item_extractions / item_extraction_items / item_extraction_jobs | 28 / 28 / 33 |
| document_extraction_results / anyapi_requests | 5 / 78 |
| connected_accounts / sync_states | 4 / 4 |
| provider_sync_roots / provider_synced_items / provider_sync_jobs | 0 / 0 / 0 |
| import_jobs / import_suggestions | 20 / 20 |
| notion_imported_pages | 43 |

One Space membership is a plain text item and has no extraction-progress row; current spaces.py creates extractions only for URL-backed or uploaded-asset items. This explains 19 memberships versus 18 progress rows and is not an orphan.

## Checks that passed

All returned zero at audit time:

- Collection folder/item cross-owner associations.
- Space/item cross-owner associations.
- Uploaded asset and item owner mismatch.
- Extraction and linked saved-item owner mismatch.
- Space extraction rows without a corresponding space_items membership.
- Space extraction references whose Space owner differs from extraction owner.
- Space/imported-folder and imported-folder/item cross-owner associations.
- Notion page and saved-item owner mismatch.
- Uploaded asset records with a null item reference.
- content_type=file saved items without an uploaded asset.
- Extractions without a saved-item link.

These checks show no current examples of the tested integrity failures; they do not replace database constraints or future regression checks.

## Anomalies to reconcile before constraints or cleanup

- One item_extraction_jobs row is dead while its linked item_extractions row is completed; 31 jobs were completed and one dead job matched a failed extraction. The extra dead row may be an earlier retry/history row, but the schema does not identify a canonical attempt.
- Two space_item_extractions rows are status=completed with stage=queued.
- One failed Space extraction row has stage=running_ocr.
- item_extraction_jobs allows nonnegative attempts only by application convention (no check), and lacks the lease/status consistency check that exists on provider_sync_jobs.
- Extraction status and stage are free-form text in several columns; job status has a check, but import-job status has no check. Progress counts also lack nonnegative/bounds checks.
- The database has no RLS policies and RLS is disabled on all 31 public tables. Authorization currently depends on the FastAPI JWT/ownership checks. A forgotten filter in a future query is not stopped by the database.
- Most ownership columns are not FK-bound to an Auth user. Association FKs prove row existence, not that both associated rows have the same owner. The current sample has no tested cross-owner joins, but the invariant is enforced mostly in service code.
- The live-only import_suggestions table has provider/owner foreign-key gaps and 20 rows. Recover the missing migration and feature ownership before considering it unused.

At audit time, import_suggestions had 11 pending, 8 ignored, and 1 imported row (across new page/file kinds). Its rows are live user data even though no caller is present in this checkout.

## Payload placement and duplication

At snapshot time, 22 global extraction rows had inline JSONB. Five completed documents instead had a document_extraction_results row and no inline JSONB; the one failed document had no document result. Twelve Space rows held JSONB and all 12 values equaled their linked global JSONB. Seven Space rows held extracted text and all seven matched the global text. This verifies that the populated Space fields are copies of reusable extraction, not Space-specific analysis.

saved_items.extracted_text (77 rows) and saved_items.indexed_text (53 rows) serve capture/preview and search roles, respectively. Keep them distinct only if both are still needed by the product; document the source of truth and write path so extraction refresh does not silently leave search text stale.

## Constraints and indexes to review

- Current FKs make Space progress cascade with Space membership, and preserve the original item/global extraction when only a Space association is removed. This matches the desired data lifecycle.
- Candidate child-side indexes for measured review: anyapi_requests.extraction_id, item_extraction_jobs.extraction_id, space_item_extractions.extraction_id, sync_states.selection_id, import_suggestions.folder_id/item_id/parent_item_id, and a non-partial provider_sync_jobs index covering its root FK for completed/dead jobs.
- Likely redundant left-prefix indexes: connected_accounts_user_provider_idx and sync_selections_account_idx; confirm with EXPLAIN/usage statistics before dropping either.
- Folder category and hierarchy consistency, same-owner relationship checks, and user existence are application-enforced today. Decide which should become composite FKs or checks during the proposed design review.
