BEGIN;

-- Reverses 074. Refuses once 074-only data exists, so nothing is silently lost.
DO $$
BEGIN
  IF EXISTS (SELECT FROM public.schema_migrations WHERE version IN ('076_brain_unified_read','077_brain_identity_writers','078_brain_identity_decisions')) THEN
    RAISE EXCEPTION 'Roll back 078, 077 and 076 before 074';
  END IF;
END
$$;

DO $$
BEGIN
  IF EXISTS (SELECT FROM public.schema_migrations WHERE version='075_brain_shadow_write_path') THEN
    RAISE EXCEPTION 'Roll back 075 before 074';
  END IF;
  IF EXISTS (SELECT FROM public.brain_concepts WHERE kind<>'untyped')
     OR EXISTS (SELECT FROM public.brain_result_concepts WHERE evidence ? 'version') THEN
    RAISE EXCEPTION 'Typed concepts or version 2 evidence exist; refusing to roll back 074';
  END IF;
END
$$;

DROP TRIGGER brain_space_selection ON public.space_item_extraction_states;
CREATE TRIGGER brain_space_selection AFTER INSERT OR UPDATE OF extraction_id,pinned_result_id OR DELETE ON public.space_item_extraction_states
  FOR EACH ROW EXECUTE FUNCTION extraction_lease.brain_selection_changed();
ALTER TABLE public.space_item_extraction_states
  DROP CONSTRAINT space_item_states_pin_result_fk,
  DROP CONSTRAINT space_item_states_pin_mode_check,
  DROP CONSTRAINT space_item_states_owner_extraction_fk;
ALTER TABLE public.extraction_results DROP CONSTRAINT extraction_results_pin_target_key;
ALTER TABLE public.brain_result_concepts DROP CONSTRAINT brain_result_concepts_evidence_shape_check;
DROP FUNCTION public.brain_evidence_valid(jsonb);
DROP FUNCTION public.brain_evidence_span_valid(jsonb);

SET LOCAL ROLE contexo_lease_owner;
CREATE OR REPLACE FUNCTION extraction_lease.finish_brain(p_job uuid,p_generation bigint,p_capability bytea,p_model text,p_concepts jsonb)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.brain_concept_jobs; c record; cid uuid;
BEGIN
  j:=extraction_lease.lock_brain(p_job,p_generation,p_capability);
  IF jsonb_typeof(p_concepts) IS DISTINCT FROM 'array' OR jsonb_array_length(p_concepts)>8 OR length(p_model) NOT BETWEEN 1 AND 160 THEN
    RAISE EXCEPTION 'Invalid concept output' USING ERRCODE='22023';
  END IF;
  -- Stable lock order prevents concurrent result jobs deadlocking on shared concepts.
  FOR c IN SELECT * FROM jsonb_to_recordset(p_concepts) AS x(name text,normalized_name text,description text,confidence real,evidence jsonb)
    ORDER BY normalized_name LOOP
    IF c.confidence IS NULL OR c.confidence<0.7::real OR c.confidence>1::real OR jsonb_typeof(c.evidence) IS DISTINCT FROM 'object' THEN
      RAISE EXCEPTION 'Invalid concept evidence' USING ERRCODE='22023';
    END IF;
    INSERT INTO public.brain_concepts(owner_id,name,normalized_name,description)
      VALUES(j.owner_id,c.name,c.normalized_name,c.description) ON CONFLICT(owner_id,normalized_name) DO NOTHING;
    SELECT id INTO STRICT cid FROM public.brain_concepts WHERE owner_id=j.owner_id AND normalized_name=c.normalized_name;
    INSERT INTO public.brain_result_concepts(owner_id,extraction_id,result_id,concept_id,recipe_version,confidence,evidence)
      VALUES(j.owner_id,j.extraction_id,j.result_id,cid,j.recipe_version,c.confidence,c.evidence) ON CONFLICT DO NOTHING;
  END LOOP;
  UPDATE public.brain_concept_jobs SET status='completed',model=p_model,processor_login=NULL,capability_digest=NULL,
    lease_expires_at=NULL,last_error=NULL,updated_at=clock_timestamp() WHERE id=j.id;
END
$$;
RESET ROLE;

ALTER TABLE public.brain_concepts
  ADD CONSTRAINT brain_concepts_owner_id_normalized_name_key UNIQUE (owner_id,normalized_name),
  DROP CONSTRAINT brain_concepts_owner_kind_name_key;
ALTER TABLE public.brain_concepts DROP COLUMN kind;

DELETE FROM public.schema_migrations WHERE version='074_brain_typed_identity_pin_integrity';
DO $$
BEGIN
  IF to_regclass('public.schema_migration_artifacts') IS NOT NULL THEN
    DELETE FROM public.schema_migration_artifacts WHERE version='074_brain_typed_identity_pin_integrity';
  END IF;
END
$$;
COMMIT;
