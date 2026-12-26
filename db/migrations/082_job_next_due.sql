-- Event-driven dispatch: lets workers and the API ask when a job is next claimable.
-- Read-only: seconds until the next job, and per-queue counts and ages for monitoring. No tenant data.
-- Rollback (set WORKER_DISPATCH_MODE=poll first):
--   BEGIN;
--   DROP FUNCTION extraction_lease.extraction_next_due();
--   DROP FUNCTION extraction_lease.derivation_next_due();
--   DROP FUNCTION extraction_lease.queue_health();
--   DROP FUNCTION extraction_lease.unfenced_worker(name);
--   DELETE FROM public.schema_migrations WHERE version='082_job_next_due';
--   COMMIT;
BEGIN;
SET LOCAL ROLE contexo_lease_owner;

-- What a worker can claim depends on the worker, not on who is asking. 063 limits logins marked
-- contexo_staging_worker to enrolled owners. That rule applies itself when a worker calls these
-- functions, but not when the API does, so it is repeated here. Superusers are not workers.
CREATE FUNCTION extraction_lease.unfenced_worker(p_scope name)
RETURNS boolean LANGUAGE sql STABLE SET search_path=pg_catalog,pg_temp AS $$
  SELECT EXISTS(
    SELECT FROM pg_catalog.pg_roles l
    WHERE l.rolcanlogin AND NOT l.rolsuper AND pg_catalog.pg_has_role(l.oid,p_scope,'USAGE')
      AND NOT EXISTS(SELECT FROM pg_catalog.pg_auth_members m JOIN pg_catalog.pg_roles marker ON marker.oid=m.roleid
        WHERE marker.rolname='contexo_staging_worker' AND m.member=l.oid AND NOT m.admin_option))
$$;

-- Mirrors claim_jobs (044): scoped jobs only, a registered processor that can log in, one job each.
CREATE FUNCTION extraction_lease.extraction_next_due()
RETURNS double precision LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
  WITH processor AS (
    SELECT p.login FROM extraction_lease.processors p JOIN pg_catalog.pg_roles r ON r.rolname=p.login
    WHERE r.rolcanlogin AND pg_catalog.pg_has_role(r.oid,'contexo_processor_scope','MEMBER')
  ), jobs AS (
    SELECT j.status,j.available_at,j.lease_expires_at,j.scoped_processor_login
    FROM public.extraction_jobs j
    WHERE j.processing_mode='scoped' AND j.status IN ('pending','running') AND EXISTS(SELECT FROM processor)
      AND (extraction_lease.unfenced_worker('contexo_dispatch_scope')
        OR EXISTS(SELECT FROM public.staging_worker_owners s WHERE s.owner_id=j.owner_id))
  ), busy AS (
    -- While every processor holds a live lease nothing can be claimed.
    SELECT CASE WHEN count(DISTINCT scoped_processor_login)>=(SELECT count(*) FROM processor)
      THEN min(lease_expires_at) END AS until
    FROM jobs WHERE status='running' AND lease_expires_at>clock_timestamp()
      AND scoped_processor_login IN (SELECT login FROM processor)
  ), waiting AS (
    SELECT min(CASE WHEN status='pending' THEN available_at ELSE lease_expires_at END) AS at FROM jobs
  )
  SELECT CASE WHEN waiting.at IS NOT NULL
    THEN greatest(0,extract(epoch FROM coalesce(busy.until,waiting.at)-clock_timestamp()))::double precision END
  FROM busy,waiting
$$;

-- Mirrors claim_derivation (052): the item must still be in a Space. A live lease blocks only its own job.
CREATE FUNCTION extraction_lease.derivation_next_due()
RETURNS double precision LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
  SELECT CASE WHEN count(*)>0 THEN greatest(0,extract(epoch FROM
    min(CASE WHEN d.status='pending' THEN d.available_at ELSE d.lease_expires_at END)-clock_timestamp()))::double precision END
  FROM public.content_derivation_jobs d
  WHERE d.status IN ('pending','running')
    AND EXISTS(SELECT FROM public.space_saved_items m WHERE (m.owner_id,m.item_id)=(d.owner_id,d.item_id))
    AND (extraction_lease.unfenced_worker('contexo_derivation_scope')
      OR EXISTS(SELECT FROM public.staging_worker_owners s WHERE s.owner_id=d.owner_id))
$$;

-- Jobs that are due but not moving: pending past available_at, or running past their lease.
-- Counts only jobs a worker can claim, with the same rules as above.
CREATE FUNCTION extraction_lease.queue_health()
RETURNS TABLE(queue text,waiting bigint,running bigint,expired_leases bigint,oldest_overdue_seconds double precision)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
  WITH jobs AS (
    SELECT 'extraction' AS queue,j.status,j.available_at,j.lease_expires_at
    FROM public.extraction_jobs j
    WHERE j.processing_mode='scoped' AND j.status IN ('pending','running')
      AND EXISTS(SELECT FROM extraction_lease.processors p JOIN pg_catalog.pg_roles r ON r.rolname=p.login
        WHERE r.rolcanlogin AND pg_catalog.pg_has_role(r.oid,'contexo_processor_scope','MEMBER'))
      AND (extraction_lease.unfenced_worker('contexo_dispatch_scope')
        OR EXISTS(SELECT FROM public.staging_worker_owners s WHERE s.owner_id=j.owner_id))
    UNION ALL
    SELECT 'indexing',d.status,d.available_at,d.lease_expires_at
    FROM public.content_derivation_jobs d
    WHERE d.status IN ('pending','running')
      AND EXISTS(SELECT FROM public.space_saved_items m WHERE (m.owner_id,m.item_id)=(d.owner_id,d.item_id))
      AND (extraction_lease.unfenced_worker('contexo_derivation_scope')
        OR EXISTS(SELECT FROM public.staging_worker_owners s WHERE s.owner_id=d.owner_id))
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

-- The helper is for the three functions above only.
REVOKE ALL ON FUNCTION extraction_lease.unfenced_worker(name) FROM PUBLIC;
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
