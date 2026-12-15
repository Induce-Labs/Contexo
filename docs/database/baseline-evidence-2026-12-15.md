# Development baseline evidence — 15 December 2026

## Scope and result

Compared Neon project `restless-bonus-60434246`, development branch `br-long-sun-bijxozpt`, with GitHub `Induce-Labs/Contexo` main at [43deedf0684210216f7f606469ec84fcdec95bc3](https://github.com/Induce-Labs/Contexo/commit/43deedf0684210216f7f606469ec84fcdec95bc3). GitHub's comparison of `55ebe4d492fe0bc6d754dd1d9e54035ac69282a5` to main reports one merge commit and no file differences. The working checkout remains at `038a0cad79bf51e442d33b1cc873b2d7d99098aa`; no pull or checkout was performed.

**Conclusion:** the current development structure is consistent with the checked migration definitions in the scope below, including 029–031. This establishes an observed development schema inventory and source revision, but **not a proven historical deployment artifact, complete schema equivalence, or a reproducible clean-install baseline**. Reconciliation of actual executed artifact identity and an independently verified clean-install path remain open. No database write or migration was executed.

## Deployment and execution records

The development `schema_migrations` table contains 29 entries. The relevant entries are:

| Ledger entry | Recorded timestamp UTC | Source blob on pinned GitHub main |
|---|---|---|
| `029_import_suggestions` | 2026-12-14 16:29:37.046 | [`74c13a4578fb3732528de0d135b2f47f8dad3801`](https://github.com/Induce-Labs/Contexo/blob/43deedf0684210216f7f606469ec84fcdec95bc3/db/migrations/029_import_suggestions.sql) |
| `030_sync_baseline` | 2026-12-14 16:54:10.001 | [`f17f8a404394fc691c2dee40352d2b13c07332c7`](https://github.com/Induce-Labs/Contexo/blob/43deedf0684210216f7f606469ec84fcdec95bc3/db/migrations/030_sync_baseline.sql) |
| `031_folder_items_picked` | 2026-12-14 17:17:08.666 | [`2885b755fd98e9f6c2998985fd32998da0d1abb6`](https://github.com/Induce-Labs/Contexo/blob/43deedf0684210216f7f606469ec84fcdec95bc3/db/migrations/031_folder_items_picked.sql) |

The later source commit/merge does not establish which bytes were run earlier. These are Git blob identifiers for the available files, not hashes recorded at execution. The ledger has `version` and `applied_at` only; it does not record an executor, file checksum, host or deployment.

The connected Railway account exposes one project named `Contos`, with no deployment in the 14 December migration window among the available recent records. Its newest listed deployment was 29 November. No evidence ties that project to the Contexo migration execution; this does not exclude another Railway workspace or deployment platform. GitHub Actions returned no push or pull-request runs for source commit `55ebe4d` or merge commit `43deedf`. A Neon PostgreSQL endpoint log search for `029_import_suggestions` from 16:20 to 17:30 UTC on 14 December returned zero matching records; logging configuration and retention are unknown, so absence does not prove no execution. Neon project operations in that window provided no execution artifact. None of these sources identifies the operator or exact migration bytes.

## Schema comparison

The name and type comparison parsed the 28 SQL migration files in the local checkout plus the three recovered 029–031 files from pinned GitHub main. GitHub's comparison of checkout commit `038a0ca` to pinned main lists only 029–031 as migration file changes; its comparison from the recovered source commit to main reports no file changes. It compared declarations to a fresh read-only PostgreSQL catalog snapshot:

| Check | Result | Scope |
|---|---|---|
| Declared public tables | 31 expected, 31 observed; no name differences | `CREATE TABLE IF NOT EXISTS` declarations only. |
| Declared public columns | 235 expected, 235 observed; no name differences | CREATE TABLE columns and ADD COLUMN statements, recognizing the types used by these migrations. |
| Column data types | All 235 parsed column types match PostgreSQL `information_schema` | Type names only; this is not a complete comparison of every default, nullability, generated expression, collation or constraint. |
| Explicitly named indexes | All 36 distinct named CREATE INDEX declarations are present | Name presence only; full index definitions were not compared for every migration. The live catalog reports 76 total indexes, including constraint indexes. |
| 029 targeted definition | `import_suggestions` columns, types, nullability, defaults, checks, PK, unique key, FKs/delete actions and named pending index agree with recovered source. `notion_imported_pages.source_version` is nullable text. | Compared against live PostgreSQL catalog, including the partial-index definition. |
| 030 targeted definition | Both `sync_baselined` columns are non-null boolean with `false` default. | The update in 030 is data-dependent. At inspection, zero currently suggested parent pages were unbaselined; present state cannot prove which rows were updated in 2026-12-14. |
| 031 targeted definition | `imported_folder_items.picked_individually` is non-null boolean with `false` default. | Catalog definition; does not reconstruct historical row values. |

The comparison intentionally did not execute the files. `IF NOT EXISTS`, later alterations, historical backfills and ledger aliases mean matching names and types do not prove that running migrations from scratch produces an identical database. In particular, constraints, defaults, generated expressions, all index definitions, grants, RLS, sequences, triggers, functions and data backfills across **all** migrations were not exhaustively checked against a clean database. The [prior reconciliation](migration-reconciliation-2026-12-15.md) records the renamed ledger identities and the danger of rerunning `020`.

## Remaining baseline gate

1. Obtain the execution log, deployment artifact or operator record for 029–031 from the machine, CI system or provider that actually applied them. If no record exists, explicitly record historical artifact identity as **unknown**; never infer a checksum from today's GitHub files.
2. Pin the desired GitHub revision and, after resolving historical provenance under the agreed gate, rehearse a clean installation and compare complete schema definitions and required backfills in an isolated disposable environment. Do not touch the existing development or production data. Record any equivalence or mismatch explicitly.
3. Agree a non-destructive ledger reconciliation and checksum-aware future migration procedure before implementation. Do not blindly run files or add aliases; the existing runner does not recognize renamed migrations and `020` can narrow the extraction type constraint.

The architecture's prerequisite remains in effect: **no Phase 2 implementation migration until 029/030 provenance and the baseline are resolved**. A choice to accept an unknown historical artifact as an explicit, risk-assessed baseline would require the user's review; this investigation does not silently make that choice.
