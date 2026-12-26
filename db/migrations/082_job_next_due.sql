-- Event-driven dispatch: lets workers and the API ask when a job is next claimable.
-- Read-only: seconds until the next job, and per-queue counts and ages for monitoring. No tenant data.
-- Rollback (set WORKER_DISPATCH_MODE=poll first):
--   BEGIN;
--   DROP FUNCTION extraction_lease.extraction_next_due();
--   DROP FUNCTION extraction_lease.derivation_next_due();
--   DROP FUNCTION extraction_lease.queue_health();
--   DELETE FROM public.schema_migrations WHERE version='082_job_next_due';
--   COMMIT;
BEGIN;
SET LOCAL ROLE contexo_lease_owner;

CREATE FUNCTION extraction_lease.extraction_next_due()
RETURNS double precision LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
  WITH busy AS (
    -- Each processor holds one job; while all are busy nothing can be claimed.
    SELECT CASE WHEN count(*)>=(SELECT count(*) FROM extraction_lease.processors)
      THEN min(lease_expires_at) END AS until
    FROM public.extraction_jobs
    WHERE processing_mode='scoped' AND status='running' AND lease_expires_at>clock_timestamp()
  ), waiting AS (
    SELECT min(CASE WHEN status='pending' THEN available_at ELSE lease_expires_at END) AS at
    FROM public.extraction_jobs WHERE processing_mode='scoped' AND status IN ('pending','running')
  )
  SELECT CASE WHEN waiting.at IS NOT NULL
    THEN greatest(0,extract(epoch FROM coalesce(busy.until,waiting.at)-clock_timestamp()))::double precision END
  FROM busy,waiting
$$;

CREATE FUNCTION extraction_lease.derivation_next_due()
RETURNS double precision LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
  WITH busy AS (
    SELECT min(lease_expires_at) AS until FROM public.content_derivation_jobs
    WHERE status='running' AND lease_expires_at>clock_timestamp()
  ), waiting AS (
    SELECT min(CASE WHEN d.status='pending' THEN d.available_at ELSE d.lease_expires_at END) AS at
    FROM public.content_derivation_jobs d
    WHERE d.status IN ('pending','running')
      AND EXISTS(SELECT FROM public.space_saved_items m WHERE (m.owner_id,m.item_id)=(d.owner_id,d.item_id))
  )
  SELECT CASE WHEN waiting.at IS NOT NULL
    THEN greatest(0,extract(epoch FROM coalesce(busy.until,waiting.at)-clock_timestamp()))::double precision END
  FROM busy,waiting
$$;

-- Jobs that are due but not moving: pending past available_at, or running past their lease.
CREATE FUNCTION extraction_lease.queue_health()
RETURNS TABLE(queue text,waiting bigint,running bigint,expired_leases bigint,oldest_overdue_seconds double precision)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
  WITH jobs AS (
    SELECT 'extraction' AS queue,status,available_at,lease_expires_at
    FROM public.extraction_jobs WHERE processing_mode='scoped' AND status IN ('pending','running')
    UNION ALL
    SELECT 'indexing',d.status,d.available_at,d.lease_expires_at
    FROM public.content_derivation_jobs d
    WHERE d.status IN ('pending','running')
      AND EXISTS(SELECT FROM public.space_saved_items m WHERE (m.owner_id,m.item_id)=(d.owner_id,d.item_id))
  )
  SELECT queue,
    count(*) FILTER (WHERE status='pending'),
    count(*) FILTER (WHERE status='running' AND lease_expires_at>clock_timestamp()),
    count(*) FILTER (WHERE status='running' AND lease_expires_at<=clock_timestamp()),
    extract(epoch FROM clock_timestamp()-min(CASE
      WHEN status='pending' AND available_at<=clock_timestamp() THEN available_at
      WHEN status='running' AND lease_expires_at<=clock_timestamp() THEN lease_expires_at END))::double precision
  FROM jobs GROUP BY queue
$$;

REVOKE ALL ON FUNCTION extraction_lease.queue_health() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION extraction_lease.queue_health() TO contexo_api;
REVOKE ALL ON FUNCTION extraction_lease.extraction_next_due(),extraction_lease.derivation_next_due() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION extraction_lease.extraction_next_due() TO contexo_dispatch_scope;
GRANT EXECUTE ON FUNCTION extraction_lease.derivation_next_due() TO contexo_derivation_scope;
-- The API's recovery pass calls both with its API credential (DATABASE_API_URL).
GRANT EXECUTE ON FUNCTION extraction_lease.extraction_next_due(),extraction_lease.derivation_next_due() TO contexo_api;
RESET ROLE;

-- Migration 059 already grants this; repeated so the functions never depend on it.
GRANT USAGE ON SCHEMA extraction_lease TO contexo_api;

INSERT INTO public.schema_migrations(version) VALUES ('082_job_next_due');
COMMIT;
