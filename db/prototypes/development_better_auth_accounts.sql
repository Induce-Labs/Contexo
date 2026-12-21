-- Run only on the development Neon branch backing contexo-seven.
-- Keep managed identity rows, provider credentials, application IDs and data intact.
INSERT INTO contexo_auth_prototype."user" (id,name,email,"emailVerified",image,"createdAt","updatedAt")
SELECT u.id::text,u.name,u.email,u."emailVerified",u.image,u."createdAt",u."updatedAt"
FROM neon_auth."user" u
WHERE NOT coalesce(u.banned,false)
ON CONFLICT (id) DO NOTHING;

INSERT INTO contexo_auth_prototype.account (id,"accountId","providerId","userId",password,"createdAt","updatedAt")
SELECT a.id::text,a."accountId",a."providerId",a."userId"::text,
       CASE WHEN a."providerId"='credential' THEN a.password ELSE NULL END,
       a."createdAt",a."updatedAt"
FROM neon_auth.account a
JOIN contexo_auth_prototype."user" u ON u.id=a."userId"::text
WHERE a."providerId" IN ('google','credential')
ON CONFLICT (id) DO NOTHING;

DO $$
BEGIN
  IF EXISTS (
      SELECT 1 FROM neon_auth."user" u
      LEFT JOIN contexo_auth_prototype."user" n ON n.id=u.id::text
      WHERE NOT coalesce(u.banned,false)
        AND (n.id IS NULL OR n.email IS DISTINCT FROM u.email OR n."emailVerified" IS DISTINCT FROM u."emailVerified")
  ) OR EXISTS (
      SELECT 1 FROM neon_auth.account a
      JOIN neon_auth."user" u ON u.id=a."userId"
      LEFT JOIN contexo_auth_prototype.account n ON n.id=a.id::text
      WHERE NOT coalesce(u.banned,false) AND a."providerId" IN ('google','credential')
        AND (n.id IS NULL OR n."accountId" IS DISTINCT FROM a."accountId"
             OR n."providerId" IS DISTINCT FROM a."providerId"
             OR n."userId" IS DISTINCT FROM a."userId"::text
             OR (a."providerId"='credential' AND n.password IS DISTINCT FROM a.password))
  ) THEN
      RAISE EXCEPTION 'Self-hosted account migration verification failed';
  END IF;
END $$;

CREATE FUNCTION public.authorize_self_hosted_account(p_cutoff timestamptz, p_existing boolean)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
  subject text := nullif(current_setting('app.auth_subject',true),'');
  account public.app_users;
BEGIN
  IF subject IS NULL OR p_cutoff IS NULL OR NOT EXISTS (
    SELECT 1 FROM contexo_auth_prototype."user" u WHERE u.id=subject AND u."emailVerified"
  ) OR EXISTS (
    SELECT 1 FROM neon_auth."user" u WHERE u.id::text=subject AND coalesce(u.banned,false)
  ) THEN
    RETURN NULL;
  END IF;
  INSERT INTO public.app_users(auth_subject) VALUES(subject) ON CONFLICT(auth_subject) DO NOTHING;
  SELECT * INTO account FROM public.app_users WHERE auth_subject=subject FOR UPDATE;
  IF account.deleted_at IS NOT NULL OR (account.created_at<=p_cutoff AND NOT p_existing) THEN
    RETURN NULL;
  END IF;
  INSERT INTO public.staging_worker_owners(owner_id) VALUES(account.id) ON CONFLICT DO NOTHING;
  RETURN account.id;
END $$;

REVOKE ALL ON FUNCTION public.authorize_self_hosted_account(timestamptz,boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.authorize_self_hosted_account(timestamptz,boolean) TO contexo_api;
