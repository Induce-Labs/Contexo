# Release: shared processing of identical files (migration 083)

Base: `main` at `e5b3341`. No web change. No new settings.

## What it fixes

* A token for one Collection no longer sees the other copy's item id, file name or address.
* A copy can view the shared extracted text and retry indexing.
* Identical files no longer stay `pending`, including one added while processing is finishing.
* The request's account-row lock is released before the request does its work, and a deadlocked "add to
  Collection" is retried.

## Files

| File | Change |
|------|--------|
| `apps/api/app/services/retrieval.py` | Hide the producing item unless it is in a Collection being read |
| `apps/api/app/api/routes/spaces.py` | Shared text and retry indexing for copies; deadlock retry |
| `apps/api/app/services/spaces.py` | Lock the shared identity while adding a copy |
| `apps/api/app/core/db.py` | Commit account registration before the request's queries |
| `apps/api/app/services/extraction_worker.py` | Default worker gives every copy the result or failure |
| `db/migrations/083_scoped_shared_processing.sql` | Functions only; no table or data change |
| `db/rollbacks/083_scoped_shared_processing.sql` | Restores the previous functions |
| `apps/api/tests/…` | New `test_shared_copies.py`, one connection test, two test updates for 083 |

## Tests (local PostgreSQL 18.7, pgvector 0.8.7, synthetic data)

| Test | Result |
|------|--------|
| Focused suite on 083 (shared copies, deletion, MCP, retrieval, extraction, Collections, Telegram, sync) | 205 passed, 1 skipped, 10 deselected (Brain) |
| Shared copies, deletion and sync on 082 (new code, old schema) | 79 passed, 1 failed: an assertion that now expects 083 behaviour |
| Migration tests, three runs | 18/18 each |
| Add/finish overlap, both orders | both copies completed |
| Real upload, dispatcher, broker, processor, indexing and retrieval, on 082 and 083 | privacy, text view and retry correct on both; copies complete only with 083 |
| Rollback file on a migrated database | schema identical to 082 |

Stand-ins: object storage, sign-in and embeddings. Search quality was not tested.

## Compatibility

| Combination | Safe? |
|-------------|-------|
| New API, schema 082 | Yes. Copies can still stay `pending`, as today. |
| Old API, schema 083 | **No.** Leak remains, copies show "completed" with 404 text and retry, and a copy can stick. |
| Old and new API together, 082 | Yes, for the length of a rolling deploy. |
| Old and new workers together | Yes. Dispatcher, broker, processor and derivation worker need no code change. |

Only the `api` service (web API, MCP, Telegram) has to run the new code. Workers need no coordinated restart.
083 replaces functions in one transaction and applied while a worker transaction was open.

## Deployment order

1. Before merging: note the commit each Railway service runs. All build from `main`, so a merge may redeploy all
   of them with everything on `main`, not only this release. `extraction-processor` must be `769d8b5` or later
   (it was on 26 Dec); older ones can fail every file under 083.
2. Run the preflight below. Stop if anything differs.
3. Merge and deploy `api`. Wait until the old instance is gone. Upload one synthetic file to check health.
4. Note a restore point (history was last recorded as 6 hours).
5. Apply 083, with the owner connection and a lock timeout:

   ```powershell
   $env:PGOPTIONS='-c lock_timeout=10s'; python apps/api/scripts/apply_migration.py db/migrations/083_scoped_shared_processing.sql
   ```

   `DATABASE_URL` must be set to the production owner connection in that shell.
6. Upload the same synthetic file twice into two Collections. Both should complete and show text.

Do not run `repair.sql`. Brain jobs stay pending and Brain processing stays off.

## Preflight (read-only)

```sql
BEGIN TRANSACTION READ ONLY;
SELECT (SELECT max(version) FROM schema_migrations) AS newest,          -- 082_job_next_due
       pg_has_role(current_user, 'contexo_lease_owner', 'SET') AS can_set_role;   -- true
WITH expected(signature, md5) AS (VALUES
  ('extraction_lease.cancel_derivation()', '82a0307868d03eb95311e4fc77cca946'),
  ('extraction_lease.claim_derivation()', 'b50919197ec80abf1f6a1d59ce5a109a'),
  ('extraction_lease.claim_jobs(name)', '618b3f33efd24507c93c984ddea6b406'),
  ('extraction_lease.finish_job(uuid,bigint,bytea,jsonb,text)', '0de09c1f6bc4552ec12373b8283e1fd1'),
  ('extraction_lease.finish_job(uuid,bigint,bytea,jsonb,text,jsonb)', 'd9140a216ddf1a8090bf68f0942f708c'),
  ('extraction_lease.queue_derivation(uuid)', '85a60ee7f4241447d9b6c7e0c2db19c6'),
  ('extraction_lease.requeue_hierarchical_derivation(uuid)', '09f6de42dd5ca8d94927b76c9b286a26'),
  ('extraction_lease.set_status(extraction_jobs,text,text,text)', '4e2d234d08c6ca01a304f71f80ab99fa'))
SELECT signature, md5(replace(pg_get_functiondef(to_regprocedure(signature)), chr(13), '')) = md5 AS matches
FROM expected;                                                         -- all true
ROLLBACK;
```

## Rollback

| Failure | Do |
|---------|----|
| API deploy fails or misbehaves, before 083 | Redeploy the previous commit. The database is unchanged. |
| 083 fails to apply | Nothing to undo: it is one transaction. |
| Problem after 083 | Keep the new API. Stop `dispatcher`, run `db/rollbacks/083_scoped_shared_processing.sql`, start it again. |
| The API itself must go back after 083 | Roll back 083 first, then the API. The leak returns. |

The migration rollback does not undo data: results marked verified keep being reused, a job in progress can leave
one copy `pending`, an indexing job moved to another copy stays moved, and the apply tool's checksum row remains.
A full data rollback needs a database restore.

## Known limitations

* Copies already stuck stay stuck until the user retries or adds another copy. `repair.sql` needs its own approval.
* Adding a copy of an old, unverified result runs one new extraction.
* An indexing job stranded by a removal is picked up at the next claim; in event dispatch mode that can take until
  the 6-hour recovery check.
* The new status labels (`retrying` and others) are not in this release.
* Not tested: hosted Neon, real storage, real sign-in and embedding providers, load, PDF OCR, Brain processing.
