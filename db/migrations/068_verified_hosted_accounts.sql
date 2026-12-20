BEGIN;

-- Only a verified subject bound by the API may establish a new isolated
-- hosted workspace. Previously inherited or deleted owners are not enrolled
-- by this path. Worker access follows the same existing owner fence.
CREATE FUNCTION public.authorize_verified_hosted_account(p_cutoff timestamptz)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
  subject text := nullif(current_setting('app.auth_subject',true),'');
  account public.app_users;
BEGIN
  IF subject IS NULL OR p_cutoff IS NULL OR NOT EXISTS (
    SELECT 1 FROM neon_auth."user" u WHERE u.id::text=subject
      AND u."emailVerified" AND NOT coalesce(u.banned,false)
  ) THEN
    RETURN NULL;
  END IF;
  INSERT INTO public.app_users(auth_subject) VALUES(subject) ON CONFLICT(auth_subject) DO NOTHING;
  SELECT * INTO account FROM public.app_users WHERE auth_subject=subject FOR UPDATE;
  IF account.deleted_at IS NOT NULL OR account.created_at<=p_cutoff THEN
    RETURN NULL;
  END IF;
  INSERT INTO public.staging_worker_owners(owner_id) VALUES(account.id) ON CONFLICT DO NOTHING;
  RETURN account.id;
END $$;
REVOKE ALL ON FUNCTION public.authorize_verified_hosted_account(timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.authorize_verified_hosted_account(timestamptz) TO contexo_api;

INSERT INTO public.schema_migrations(version) VALUES ('068_verified_hosted_accounts');
COMMIT;
