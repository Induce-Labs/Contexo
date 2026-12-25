BEGIN;

-- Phase A of Brain persistence: typed identity, evidence envelope and pin integrity.
-- Additive. Existing concepts stay 'untyped'; no type is guessed. V1 writes are unchanged
-- apart from naming the 'untyped' namespace. Rollback: db/rollbacks/074_brain_typed_identity_pin_integrity.sql

ALTER TABLE public.brain_concepts ADD COLUMN kind text NOT NULL DEFAULT 'untyped'
  CONSTRAINT brain_concepts_kind_check CHECK (kind IN ('untyped','concept','entity'));
ALTER TABLE public.brain_concepts
  ADD CONSTRAINT brain_concepts_owner_kind_name_key UNIQUE (owner_id,kind,normalized_name),
  DROP CONSTRAINT brain_concepts_owner_id_normalized_name_key;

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
    INSERT INTO public.brain_concepts(owner_id,kind,name,normalized_name,description)
      VALUES(j.owner_id,'untyped',c.name,c.normalized_name,c.description) ON CONFLICT(owner_id,kind,normalized_name) DO NOTHING;
    SELECT id INTO STRICT cid FROM public.brain_concepts WHERE owner_id=j.owner_id AND kind='untyped' AND normalized_name=c.normalized_name;
    INSERT INTO public.brain_result_concepts(owner_id,extraction_id,result_id,concept_id,recipe_version,confidence,evidence)
      VALUES(j.owner_id,j.extraction_id,j.result_id,cid,j.recipe_version,c.confidence,c.evidence) ON CONFLICT DO NOTHING;
  END LOOP;
  UPDATE public.brain_concept_jobs SET status='completed',model=p_model,processor_login=NULL,capability_digest=NULL,
    lease_expires_at=NULL,last_error=NULL,updated_at=clock_timestamp() WHERE id=j.id;
END
$$;
RESET ROLE;

-- Structural check only. Exact-excerpt verification against the source stays with the writer.
CREATE FUNCTION public.brain_evidence_span_valid(s jsonb)
RETURNS boolean LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog,pg_temp AS $$
BEGIN
  IF jsonb_typeof(s) IS DISTINCT FROM 'object' OR jsonb_typeof(s->'locator') IS DISTINCT FROM 'object'
     OR jsonb_typeof(s->'offset') IS DISTINCT FROM 'number' OR jsonb_typeof(s->'length') IS DISTINCT FROM 'number'
     OR jsonb_typeof(s->'sha256') IS DISTINCT FROM 'string' THEN
    RETURN false;
  END IF;
  RETURN (s->>'offset')::numeric>=0 AND (s->>'length')::numeric>=1
    AND (s->>'offset')::numeric%1=0 AND (s->>'length')::numeric%1=0
    AND s->>'sha256' ~ '^[0-9a-f]{64}$';
END
$$;

-- Accepts the legacy one-span object, or version 2: ordered contributors, each with exact spans.
CREATE FUNCTION public.brain_evidence_valid(e jsonb)
RETURNS boolean LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog,pg_temp AS $$
DECLARE c jsonb; s jsonb;
BEGIN
  IF jsonb_typeof(e) IS DISTINCT FROM 'object' THEN RETURN false; END IF;
  IF NOT e ? 'version' THEN RETURN public.brain_evidence_span_valid(e); END IF;
  IF e->'version' IS DISTINCT FROM '2'::jsonb OR jsonb_typeof(e->'resolver') IS DISTINCT FROM 'string'
     OR jsonb_typeof(e->'contributors') IS DISTINCT FROM 'array' THEN
    RETURN false;
  END IF;
  IF jsonb_array_length(e->'contributors')=0 THEN RETURN false; END IF;
  FOR c IN SELECT value FROM jsonb_array_elements(e->'contributors') LOOP
    IF jsonb_typeof(c->'label') IS DISTINCT FROM 'string' OR jsonb_typeof(c->'spans') IS DISTINCT FROM 'array' THEN
      RETURN false;
    END IF;
    IF jsonb_array_length(c->'spans')=0 THEN RETURN false; END IF;
    FOR s IN SELECT value FROM jsonb_array_elements(c->'spans') LOOP
      IF NOT public.brain_evidence_span_valid(s) THEN RETURN false; END IF;
    END LOOP;
  END LOOP;
  RETURN true;
END
$$;
ALTER TABLE public.brain_result_concepts
  ADD CONSTRAINT brain_result_concepts_evidence_shape_check CHECK (public.brain_evidence_valid(evidence));

-- A selected extraction must belong to the same owner as the membership.
ALTER TABLE public.space_item_extraction_states
  ADD CONSTRAINT space_item_states_owner_extraction_fk FOREIGN KEY (owner_id,extraction_id)
    REFERENCES public.extraction_identities(owner_id,id) ON DELETE SET NULL (extraction_id);

-- A pin names one immutable result of this member's own item, and nothing else.
ALTER TABLE public.extraction_results
  ADD CONSTRAINT extraction_results_pin_target_key UNIQUE (owner_id,item_id,extraction_id,content_version_id,id);
ALTER TABLE public.space_item_extraction_states
  ADD CONSTRAINT space_item_states_pin_mode_check CHECK (
    (selection_mode='follow_latest' AND pinned_extraction_id IS NULL AND pinned_content_version_id IS NULL
      AND pinned_result_id IS NULL)
    OR (selection_mode='pinned' AND extraction_id IS NOT NULL AND pinned_extraction_id IS NOT NULL
      AND pinned_content_version_id IS NOT NULL AND pinned_result_id IS NOT NULL
      AND extraction_id=pinned_extraction_id)),
  ADD CONSTRAINT space_item_states_pin_result_fk
    FOREIGN KEY (owner_id,item_id,pinned_extraction_id,pinned_content_version_id,pinned_result_id)
    REFERENCES public.extraction_results(owner_id,item_id,extraction_id,content_version_id,id);

DROP TRIGGER brain_space_selection ON public.space_item_extraction_states;
CREATE TRIGGER brain_space_selection AFTER INSERT OR DELETE OR UPDATE OF
    extraction_id,selection_mode,pinned_extraction_id,pinned_content_version_id,pinned_result_id
  ON public.space_item_extraction_states
  FOR EACH ROW EXECUTE FUNCTION extraction_lease.brain_selection_changed();

INSERT INTO public.schema_migrations(version) VALUES ('074_brain_typed_identity_pin_integrity');
COMMIT;
