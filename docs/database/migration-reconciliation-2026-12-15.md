# Migration history reconciliation — development, 15 December 2026

This is an evidence-backed **provisional development baseline**, not a ledger repair or proof of exact executed bytes. It uses the Neon development branch `br-long-sun-bijxozpt` and checkout `038a0ca`; GitHub has a newer commit. No migration was executed, no ledger row was changed, and no user data was modified. Earlier audit documents describe their December 14 snapshot and must not be mistaken for this later state. The later [deployment and schema comparison](baseline-evidence-2026-12-15.md) pins GitHub main and documents the limits of the evidence.

## Recovered historical sources

GitHub commit [55ebe4d: sync suggestions](https://github.com/Induce-Labs/Contexo/commit/55ebe4d492fe0bc6d754dd1d9e54035ac69282a5) contains these historical files, also available on GitHub main. Their Git blob IDs below identify the recovered file contents; they are not a database-side checksum of the SQL that ran. They are not present in this older checkout.

| Ledger version | Recovered source | Git blob ID | Development evidence |
|---|---|---|---|
| `029_import_suggestions` | [029_import_suggestions.sql](https://github.com/Induce-Labs/Contexo/blob/55ebe4d492fe0bc6d754dd1d9e54035ac69282a5/db/migrations/029_import_suggestions.sql) | `74c13a4578fb3732528de0d135b2f47f8dad3801` | Ledger `2026-12-14 16:29:37 UTC`; current `import_suggestions` columns, nullability, defaults, primary/foreign/unique/check constraints and pending index agree with recovered DDL; `notion_imported_pages.source_version text` exists. |
| `030_sync_baseline` | [030_sync_baseline.sql](https://github.com/Induce-Labs/Contexo/blob/55ebe4d492fe0bc6d754dd1d9e54035ac69282a5/db/migrations/030_sync_baseline.sql) | `f17f8a404394fc691c2dee40352d2b13c07332c7` | Ledger `2026-12-14 16:54:10 UTC`; both `imported_folders.sync_baselined` and `notion_imported_pages.sync_baselined` are non-null boolean default false. The file also updates selected Notion pages; current state is consistent with its condition but cannot prove which rows it changed at execution time. |
| `031_folder_items_picked` | [031_folder_items_picked.sql](https://github.com/Induce-Labs/Contexo/blob/55ebe4d492fe0bc6d754dd1d9e54035ac69282a5/db/migrations/031_folder_items_picked.sql) | `2885b755fd98e9f6c2998985fd32998da0d1abb6` | Ledger `2026-12-14 17:17:08 UTC`; `imported_folder_items.picked_individually` is non-null boolean default false. The December 14 audit omitted this later ledger entry. |

The three ledger timestamps predate the recovered commit. The ledger contains no checksums or deployment artifact reference. Matching definitions and names are strong evidence of a common migration lineage, but the commit is not proof of the exact SQL bytes executed. Source code has now been recovered; deployment provenance remains unresolved. Preserve the files from the identified GitHub commit when updating the checkout, rather than fabricating replacements. Do not rerun these migrations merely to record them.

The newer [sync_suggestions.py](https://github.com/Induce-Labs/Contexo/blob/55ebe4d492fe0bc6d754dd1d9e54035ac69282a5/apps/api/app/services/sync_suggestions.py) reads and writes `import_suggestions` and both `sync_baselined` columns. This supersedes the earlier statement that no application consumer exists: none exists in checkout `038a0ca`, but it does exist in the newer GitHub commit. On this check the development table had 76 suggestions and 10 individually picked folder items; counts are time-sensitive user data, not test fixtures.

## Name reconciliation

Development ledger had 29 rows at inspection. For checked-in versions `001`, `003`–`019`, `021`, `022` and `024_space_folders`, the matching filename stem appears in the ledger. This is name agreement only; without applied checksums it does not establish source byte identity or a full schema comparison. The exceptions are:

| Checkout file | Observed ledger identity | Evidence and disposition |
|---|---|---|
| `002_add_instagram_source_section.sql` | none | The file itself does not insert a `schema_migrations` row. Current `saved_items_source_section_check` includes Instagram. That explains why running it through the existing runner would not leave a ledger record; it does not prove who executed it or when. Record effect as observed, execution history unknown. |
| `020_social_platform_extractions.sql` | none | Initial `018_space_extractions.sql` already allowed `webpage`, `social_profile`, and `social_post`; later migrations widened the live check to include `document` and `image`. Therefore its intended social-type effect is covered by the current check, but execution of `020` itself is unproven. **Do not rerun:** it replaces the current check with only the original three values; live rows include 8 documents and 11 images, so validation would fail or the database would lose support for those types if data differed. |
| `023_import_jobs.sql` | `018_import_jobs` | `git diff fe67e2d:db/migrations/018_import_jobs.sql HEAD:db/migrations/023_import_jobs.sql` shows only the inserted ledger name changed. The historical ledger name corresponds to the earlier file; filename alone is not an identity. |
| `025_document_extractions.sql` | `023_document_extractions` | Commit `27be2cf` renumbered the file; the old and new SQL differ only in inserted ledger name. |
| `026_document_extraction_search.sql` | `024_document_extraction_search` | Same renumbering and ledger-only text difference. |
| `027_backfill_space_documents.sql` | `025_backfill_space_documents` | Same renumbering and ledger-only text difference. This file performs data writes; do not rerun based on the changed name. |
| `028_image_extractions.sql` | `026_image_extractions` | Same renumbering and ledger-only text difference. |
| Not in this checkout | `029_import_suggestions`, `030_sync_baseline`, `031_folder_items_picked` | Recovered from GitHub as above. Current checkout is behind GitHub and newer application code uses these features. |

Numbers are not unique migration identities: for example the historical `018_import_jobs` and `018_space_extractions` are different changes; likewise two distinct historical `024` entries exist. Never infer equivalence from a numeric prefix.

## Baseline and next steps

1. Pin the intended application revision and obtain the recovered GitHub commit and files through the normal reviewed update of the checkout. Preserve local changes and coordinate with the user before any merge that would overwrite them. The newer app and migrations must be considered together, because sync consumers are present there.
2. Recover the deployment artifact or operator record for 029–031 and establish the actual source/checksum used, if available. Otherwise record the precise uncertainty: files are recovered and their visible effects match, but exact executed bytes are not verifiable from the current ledger.
3. Compare a complete current development schema and relevant data-dependent effects against the pinned source revision; inspect other deployment environments separately before claiming they have the same baseline. Counts and data checks here are snapshots, not proof of the original historical update.
4. Design a reviewed, non-destructive adoption strategy that distinguishes historical names and observed effects from verified applied artifacts. Existing `apply_migration.py` checks only a filename stem and the SQL files themselves write their ledger entries; it neither recognizes aliases nor verifies hashes. Do not add alias rows, modify ledger history, replay files or run a bulk migration sequence as part of this investigation. In particular 020, 027, 028 and 030 can affect constraints or data if rerun.
5. Establish and validate a checksum-aware manifest and clean-install pathway on a disposable environment only after an explicit reconciliation design, provenance/baseline resolution and appropriate authorization. Preserve any unknown status rather than claiming a checksum that the historical runner never recorded.

The previously agreed hard prerequisite remains: no Phase 2 implementation migrations until migration provenance and the baseline are resolved. This investigation materially narrows the gap; it does not yet establish an authoritative reproducible baseline or authorize writes.
