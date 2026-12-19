BEGIN;

CREATE TABLE public.mcp_access_tokens (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id uuid NOT NULL REFERENCES public.app_users(id) ON DELETE CASCADE,
  label text NOT NULL CHECK(length(label) BETWEEN 1 AND 100),
  token_digest bytea NOT NULL UNIQUE CHECK(octet_length(token_digest)=32),
  space_ids uuid[] NOT NULL CHECK(cardinality(space_ids) BETWEEN 1 AND 50 AND array_position(space_ids,NULL) IS NULL),
  created_at timestamptz NOT NULL DEFAULT transaction_timestamp(),
  expires_at timestamptz NOT NULL,
  revoked_at timestamptz,
  CHECK(expires_at>created_at AND expires_at<=created_at+interval '24 hours')
);
CREATE INDEX mcp_access_tokens_owner_idx ON public.mcp_access_tokens(owner_id,created_at DESC);
ALTER TABLE public.mcp_access_tokens ENABLE ROW LEVEL SECURITY;
CREATE POLICY mcp_tokens_api_owner ON public.mcp_access_tokens TO contexo_api
  USING(owner_id=public.app_current_owner_id()) WITH CHECK(owner_id=public.app_current_owner_id());
GRANT SELECT(id,owner_id,label,space_ids,created_at,expires_at,revoked_at),
  INSERT(owner_id,label,token_digest,space_ids,expires_at), UPDATE(revoked_at)
  ON public.mcp_access_tokens TO contexo_api;

CREATE ROLE contexo_mcp_token_reader NOLOGIN;
GRANT USAGE ON SCHEMA public TO contexo_mcp_token_reader;
GRANT SELECT(id,owner_id,token_digest,space_ids,expires_at,revoked_at)
  ON public.mcp_access_tokens TO contexo_mcp_token_reader;
GRANT SELECT(id,auth_subject) ON public.app_users TO contexo_mcp_token_reader;
CREATE POLICY mcp_tokens_reader ON public.mcp_access_tokens FOR SELECT TO contexo_mcp_token_reader USING(true);
CREATE POLICY mcp_token_subject ON public.app_users FOR SELECT TO contexo_mcp_token_reader USING(true);
GRANT contexo_mcp_token_reader TO CURRENT_USER;
GRANT CREATE ON SCHEMA public TO contexo_mcp_token_reader;
SET LOCAL ROLE contexo_mcp_token_reader;
CREATE FUNCTION public.resolve_mcp_token(p_digest bytea)
RETURNS TABLE(token_id uuid,subject text,space_ids uuid[],expires_at timestamptz)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
  SELECT t.id,u.auth_subject,t.space_ids,t.expires_at
  FROM public.mcp_access_tokens t JOIN public.app_users u ON u.id=t.owner_id
  WHERE octet_length(p_digest)=32 AND t.token_digest=p_digest
    AND t.revoked_at IS NULL AND t.expires_at>clock_timestamp()
$$;
REVOKE ALL ON FUNCTION public.resolve_mcp_token(bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.resolve_mcp_token(bytea) TO contexo_api;
RESET ROLE;
REVOKE CREATE ON SCHEMA public FROM contexo_mcp_token_reader;
REVOKE contexo_mcp_token_reader FROM CURRENT_USER;
INSERT INTO public.schema_migrations(version) VALUES ('061_mcp_access_tokens');
COMMIT;
