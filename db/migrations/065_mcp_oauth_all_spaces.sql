BEGIN;

ALTER TABLE public.mcp_oauth_space_grants
  ADD COLUMN all_spaces boolean NOT NULL DEFAULT false,
  DROP CONSTRAINT mcp_oauth_space_grants_space_ids_check,
  ADD CONSTRAINT mcp_oauth_space_grants_scope_check CHECK (
    (all_spaces AND cardinality(space_ids) = 0)
    OR (NOT all_spaces AND cardinality(space_ids) BETWEEN 1 AND 50
        AND array_position(space_ids, NULL) IS NULL)
  );

INSERT INTO public.schema_migrations(version) VALUES ('065_mcp_oauth_all_spaces');
COMMIT;
