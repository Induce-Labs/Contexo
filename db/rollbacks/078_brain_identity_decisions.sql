BEGIN;

-- Refuses once decisions exist, so nothing is silently lost.
DO $$
BEGIN
  IF EXISTS (SELECT FROM public.brain_identity_decisions) THEN
    RAISE EXCEPTION 'Identity decisions exist; refusing to roll back 078';
  END IF;
END
$$;

DROP TABLE public.brain_identity_decisions;

DELETE FROM public.schema_migrations WHERE version='078_brain_identity_decisions';
DO $$
BEGIN
  IF to_regclass('public.schema_migration_artifacts') IS NOT NULL THEN
    DELETE FROM public.schema_migration_artifacts WHERE version='078_brain_identity_decisions';
  END IF;
END
$$;
COMMIT;
