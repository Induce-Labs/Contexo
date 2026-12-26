BEGIN;

DO $$
BEGIN
  IF EXISTS (SELECT FROM public.schema_migrations WHERE version='079_brain_topic_label_isolation') THEN
    RAISE EXCEPTION 'Roll back 079 before 076';
  END IF;
END
$$;

DROP FUNCTION public.brain_visible(uuid,uuid[],text);
REVOKE SELECT(owner_id,extraction_id,result_id,recipe_version,status) ON public.brain_concept_jobs FROM contexo_api;
REVOKE SELECT ON public.brain_concepts,public.brain_result_concepts FROM contexo_api;
DELETE FROM public.schema_migrations WHERE version='076_brain_unified_read';
DO $$
BEGIN
  IF to_regclass('public.schema_migration_artifacts') IS NOT NULL THEN
    DELETE FROM public.schema_migration_artifacts WHERE version='076_brain_unified_read';
  END IF;
END
$$;
COMMIT;
