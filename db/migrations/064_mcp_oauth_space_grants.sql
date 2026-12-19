BEGIN;

CREATE TABLE public.mcp_oauth_space_grants (
  owner_id uuid NOT NULL REFERENCES public.app_users(id) ON DELETE CASCADE,
  client_id text NOT NULL CHECK(length(client_id) BETWEEN 1 AND 2048),
  space_ids uuid[] NOT NULL CHECK(cardinality(space_ids) BETWEEN 1 AND 50 AND array_position(space_ids,NULL) IS NULL),
  updated_at timestamptz NOT NULL DEFAULT transaction_timestamp(),
  revoked_at timestamptz,
  PRIMARY KEY(owner_id,client_id)
);

ALTER TABLE public.mcp_oauth_space_grants ENABLE ROW LEVEL SECURITY;
CREATE POLICY mcp_oauth_grants_owner ON public.mcp_oauth_space_grants TO contexo_api
  USING(owner_id=public.app_current_owner_id()) WITH CHECK(owner_id=public.app_current_owner_id());
REVOKE ALL ON public.mcp_oauth_space_grants FROM PUBLIC;
GRANT SELECT,INSERT,UPDATE ON public.mcp_oauth_space_grants TO contexo_api;

INSERT INTO public.schema_migrations(version) VALUES ('064_mcp_oauth_space_grants');
COMMIT;
