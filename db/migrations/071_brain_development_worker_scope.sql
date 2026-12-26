BEGIN;

-- Development Brain processors must not use staging-marked derivation logins.
-- This independent role grants only Brain assignment operations and a restrictive
-- policy excludes staging owners even when job selection occurs concurrently.
CREATE ROLE contexo_brain_development_scope NOLOGIN;
GRANT USAGE ON SCHEMA extraction_lease TO contexo_brain_development_scope;
GRANT EXECUTE ON FUNCTION extraction_lease.claim_brain(),
  extraction_lease.brain_input(uuid,bigint,bytea),
  extraction_lease.finish_brain(uuid,bigint,bytea,text,jsonb),
  extraction_lease.fail_brain(uuid,bigint,bytea,text,integer)
  TO contexo_brain_development_scope;

CREATE POLICY brain_development_fence ON public.brain_concept_jobs
AS RESTRICTIVE TO contexo_lease_owner
USING (
  NOT EXISTS (
    SELECT FROM pg_catalog.pg_auth_members m
    JOIN pg_catalog.pg_roles marker ON marker.oid=m.roleid
    JOIN pg_catalog.pg_roles login ON login.oid=m.member
    WHERE marker.rolname='contexo_brain_development_scope'
      AND login.rolname=session_user AND NOT m.admin_option
  ) OR NOT EXISTS (
    SELECT FROM public.staging_worker_owners s WHERE s.owner_id=brain_concept_jobs.owner_id
  )
);

INSERT INTO public.schema_migrations(version) VALUES ('071_brain_development_worker_scope');
COMMIT;
