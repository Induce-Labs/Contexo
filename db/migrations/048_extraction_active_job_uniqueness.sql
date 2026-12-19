BEGIN;

-- The historical pending-only index does not protect against a duplicate
-- enqueue while the original job holds a lease.
CREATE UNIQUE INDEX extraction_jobs_one_active_idx
  ON public.extraction_jobs (extraction_id)
  WHERE status IN ('pending','running');

INSERT INTO public.schema_migrations(version)
VALUES ('048_extraction_active_job_uniqueness');

COMMIT;
