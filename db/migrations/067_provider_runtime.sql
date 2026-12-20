BEGIN;

-- OAuth callbacks do not carry the application's JWT. Consume only an exact,
-- unexpired, high-entropy state and recover its owner before applying RLS.
CREATE FUNCTION public.consume_provider_oauth_state(p_hash text, p_provider text)
RETURNS TABLE(user_id text, encrypted_payload text)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
  DELETE FROM public.provider_oauth_states s
  WHERE s.state_hash=p_hash AND s.provider=p_provider AND s.expires_at>clock_timestamp()
  RETURNING s.user_id,s.encrypted_payload;
$$;
CREATE FUNCTION public.consume_notion_oauth_state(p_hash text)
RETURNS TABLE(user_id text)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
  DELETE FROM public.notion_oauth_states s
  WHERE s.state_hash=p_hash AND s.expires_at>clock_timestamp()
  RETURNING s.user_id;
$$;
REVOKE ALL ON FUNCTION public.consume_provider_oauth_state(text,text),public.consume_notion_oauth_state(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.consume_provider_oauth_state(text,text),public.consume_notion_oauth_state(text) TO contexo_api;

-- The hosted development API's import scanner and webhook handler do not
-- need extraction permissions or provider access tokens. Fence all tenant
-- queue reads/writes to the same enrolled owners as the scoped workers.
CREATE ROLE contexo_provider_worker_scope NOLOGIN;
GRANT USAGE ON SCHEMA public TO contexo_provider_worker_scope;
GRANT SELECT ON public.staging_worker_owners TO contexo_provider_worker_scope;
GRANT SELECT,UPDATE ON public.import_jobs TO contexo_provider_worker_scope;
GRANT SELECT,UPDATE(status) ON public.connected_accounts TO contexo_provider_worker_scope;
GRANT SELECT ON public.provider_sync_roots TO contexo_provider_worker_scope;
GRANT SELECT,INSERT ON public.provider_sync_jobs TO contexo_provider_worker_scope;
GRANT SELECT,INSERT ON public.notion_webhook_secret TO contexo_provider_worker_scope;

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['import_jobs','connected_accounts','provider_sync_roots','provider_sync_jobs'] LOOP
    EXECUTE format('CREATE POLICY provider_worker_owner_policy ON public.%I TO contexo_provider_worker_scope USING (owner_id IN (SELECT owner_id FROM public.staging_worker_owners)) WITH CHECK (owner_id IN (SELECT owner_id FROM public.staging_worker_owners))',t);
  END LOOP;
END $$;

INSERT INTO public.schema_migrations(version) VALUES ('067_provider_runtime');
COMMIT;
