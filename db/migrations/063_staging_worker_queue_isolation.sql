BEGIN;

-- Grant this marker only to the staging dispatcher, processor, broker and
-- derivation logins, using direct membership without ADMIN OPTION. Checking session_user keeps
-- the boundary inside SECURITY DEFINER lease operations. A catalog check
-- avoids classifying elevated administrators as staging members.
CREATE ROLE contexo_staging_worker NOLOGIN;

CREATE TABLE public.staging_worker_owners (
  owner_id uuid PRIMARY KEY REFERENCES public.app_users(id) ON DELETE CASCADE
);
REVOKE ALL ON public.staging_worker_owners FROM PUBLIC;
GRANT SELECT ON public.staging_worker_owners TO contexo_lease_owner;

CREATE POLICY staging_extraction_owner_fence ON public.extraction_jobs
AS RESTRICTIVE TO contexo_lease_owner
USING (
  NOT EXISTS (
    SELECT FROM pg_catalog.pg_auth_members m
    JOIN pg_catalog.pg_roles marker ON marker.oid = m.roleid
    JOIN pg_catalog.pg_roles login ON login.oid = m.member
    WHERE marker.rolname = 'contexo_staging_worker' AND login.rolname = session_user AND NOT m.admin_option
  ) OR
  EXISTS (SELECT FROM public.staging_worker_owners s WHERE s.owner_id = extraction_jobs.owner_id)
);

CREATE POLICY staging_derivation_owner_fence ON public.content_derivation_jobs
AS RESTRICTIVE TO contexo_lease_owner
USING (
  NOT EXISTS (
    SELECT FROM pg_catalog.pg_auth_members m
    JOIN pg_catalog.pg_roles marker ON marker.oid = m.roleid
    JOIN pg_catalog.pg_roles login ON login.oid = m.member
    WHERE marker.rolname = 'contexo_staging_worker' AND login.rolname = session_user AND NOT m.admin_option
  ) OR
  EXISTS (SELECT FROM public.staging_worker_owners s WHERE s.owner_id = content_derivation_jobs.owner_id)
);

INSERT INTO public.schema_migrations(version) VALUES ('063_staging_worker_queue_isolation');
COMMIT;
