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

-- Per-queue counts and ages for monitoring. The API decides what is wrong (coordinator.problems).
-- Only claimable jobs count as waiting, scheduled, running or expired. unclaimable: the owner is
-- allowed but no processor can take the job. ineligible: no worker may take it (other owner, legacy
-- mode, item no longer in a Space). idle_seconds: since a worker last claimed or finished a job.
CREATE FUNCTION extraction_lease.queue_health()
RETURNS TABLE(queue text,waiting bigint,scheduled bigint,running bigint,expired_leases bigint,
  unclaimable bigint,ineligible bigint,recent_failures bigint,
  oldest_waiting_seconds double precision,oldest_heartbeat_seconds double precision,idle_seconds double precision)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
  WITH usable AS (
    SELECT EXISTS(SELECT FROM extraction_lease.processors p JOIN pg_catalog.pg_roles r ON r.rolname=p.login
      WHERE r.rolcanlogin AND pg_catalog.pg_has_role(r.oid,'contexo_processor_scope','MEMBER')) AS processor
  ), jobs AS (
    SELECT 'extraction' AS queue,j.status,j.available_at,j.lease_expires_at,j.updated_at,
      j.processing_mode='scoped' AND (extraction_lease.unfenced_worker('contexo_dispatch_scope')
        OR EXISTS(SELECT FROM public.staging_worker_owners s WHERE s.owner_id=j.owner_id)) AS allowed,
      usable.processor AS served
    FROM public.extraction_jobs j,usable
    WHERE j.status IN ('pending','running') OR (j.status='dead' AND j.processing_mode='scoped'
      AND j.updated_at>clock_timestamp()-interval '1 hour')
    UNION ALL
    SELECT 'indexing',d.status,d.available_at,d.lease_expires_at,d.updated_at,
      EXISTS(SELECT FROM public.space_saved_items m WHERE (m.owner_id,m.item_id)=(d.owner_id,d.item_id))
        AND (extraction_lease.unfenced_worker('contexo_derivation_scope')
          OR EXISTS(SELECT FROM public.staging_worker_owners s WHERE s.owner_id=d.owner_id)),
      true
    FROM public.content_derivation_jobs d
    WHERE d.status IN ('pending','running')
      OR (d.status='dead' AND d.updated_at>clock_timestamp()-interval '1 hour')
  ), progress AS (
    SELECT 'extraction' AS queue,greatest(max(a.started_at),max(a.finished_at)) AS at
    FROM public.extraction_job_attempts a JOIN public.extraction_jobs j ON j.id=a.job_id
    WHERE j.processing_mode='scoped'
    UNION ALL
    SELECT 'indexing',max(d.updated_at) FROM public.content_derivation_jobs d
    WHERE d.attempts>0 AND d.status<>'cancelled'
  ), counted AS (
    SELECT queue,status,available_at,lease_expires_at,updated_at,allowed,served,
      allowed AND served AS claimable FROM jobs
  )
  SELECT c.queue,
    count(*) FILTER (WHERE claimable AND status='pending' AND available_at<=clock_timestamp()),
    count(*) FILTER (WHERE claimable AND status='pending' AND available_at>clock_timestamp()),
    count(*) FILTER (WHERE claimable AND status='running' AND lease_expires_at>clock_timestamp()),
    count(*) FILTER (WHERE claimable AND status='running' AND lease_expires_at<=clock_timestamp()),
    count(*) FILTER (WHERE allowed AND NOT served AND status IN ('pending','running')),
    count(*) FILTER (WHERE NOT allowed AND status IN ('pending','running')),
    count(*) FILTER (WHERE allowed AND status='dead'),
    extract(epoch FROM clock_timestamp()-min(available_at) FILTER
      (WHERE claimable AND status='pending' AND available_at<=clock_timestamp()))::double precision,
    extract(epoch FROM clock_timestamp()-min(updated_at) FILTER
      (WHERE claimable AND status='running' AND lease_expires_at>clock_timestamp()))::double precision,
    (SELECT extract(epoch FROM clock_timestamp()-p.at)::double precision FROM progress p WHERE p.queue=c.queue)
  FROM counted c GROUP BY c.queue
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
