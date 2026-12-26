BEGIN;

-- A matching name no longer joins two typed identities. Uniqueness and the writers that rely on it change
-- together, so no writer is ever left pointing at a missing constraint. Untyped (V1) names stay unique.
-- Requires 074 and 075. Rollback: db/rollbacks/077_brain_identity_writers.sql

CREATE UNIQUE INDEX brain_concepts_untyped_name_key ON public.brain_concepts(owner_id,normalized_name) WHERE kind='untyped';
CREATE INDEX brain_concepts_name_idx ON public.brain_concepts(owner_id,kind,normalized_name);

SET LOCAL ROLE contexo_lease_owner;
-- V1: same behaviour, now naming the partial index.
CREATE OR REPLACE FUNCTION extraction_lease.finish_brain(p_job uuid,p_generation bigint,p_capability bytea,p_model text,p_concepts jsonb)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.brain_concept_jobs; c record; cid uuid;
BEGIN
  j:=extraction_lease.lock_brain(p_job,p_generation,p_capability);
  IF j.recipe_version<>'brain-v1' THEN
    RAISE EXCEPTION 'Recipe does not match this writer' USING ERRCODE='22023';
  END IF;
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
      VALUES(j.owner_id,'untyped',c.name,c.normalized_name,c.description) ON CONFLICT(owner_id,normalized_name) WHERE kind='untyped' DO NOTHING;
    SELECT id INTO STRICT cid FROM public.brain_concepts WHERE owner_id=j.owner_id AND kind='untyped' AND normalized_name=c.normalized_name;
    INSERT INTO public.brain_result_concepts(owner_id,extraction_id,result_id,concept_id,recipe_version,confidence,evidence)
      VALUES(j.owner_id,j.extraction_id,j.result_id,cid,j.recipe_version,c.confidence,c.evidence) ON CONFLICT DO NOTHING;
  END LOOP;
  UPDATE public.brain_concept_jobs SET status='completed',model=p_model,processor_login=NULL,capability_digest=NULL,
    lease_expires_at=NULL,last_error=NULL,updated_at=clock_timestamp() WHERE id=j.id;
END
$$;

-- Shadow: one identity per association.
CREATE OR REPLACE FUNCTION extraction_lease.finish_brain_shadow(p_job uuid,p_generation bigint,p_capability bytea,p_model text,p_concepts jsonb)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.brain_concept_jobs; c record; cid uuid;
BEGIN
  j:=extraction_lease.lock_brain(p_job,p_generation,p_capability);
  IF j.recipe_version<>'brain-v2-shadow' OR jsonb_typeof(p_concepts) IS DISTINCT FROM 'array'
     OR jsonb_array_length(p_concepts)>8 OR length(p_model) NOT BETWEEN 1 AND 160 THEN
    RAISE EXCEPTION 'Invalid concept output' USING ERRCODE='22023';
  END IF;
  IF (SELECT count(*)<>count(DISTINCT (x.kind,x.normalized_name)) FROM jsonb_to_recordset(p_concepts) AS x(kind text,normalized_name text)) THEN
    RAISE EXCEPTION 'Duplicate concept in one result' USING ERRCODE='22023';
  END IF;
  FOR c IN SELECT * FROM jsonb_to_recordset(p_concepts) AS x(kind text,name text,normalized_name text,confidence real,evidence jsonb)
    ORDER BY kind,normalized_name LOOP
    IF c.kind IS NULL OR c.kind NOT IN ('concept','entity') OR c.confidence IS NULL OR c.confidence<0.7::real
       OR c.confidence>1::real OR c.evidence->'version' IS DISTINCT FROM '2'::jsonb
       OR NOT public.brain_evidence_valid(c.evidence) THEN
      RAISE EXCEPTION 'Invalid concept evidence' USING ERRCODE='22023';
    END IF;
    -- Each association gets its own identity. A matching name never joins two; only a decision does.
    INSERT INTO public.brain_concepts(owner_id,kind,name,normalized_name,description)
      VALUES(j.owner_id,c.kind,c.name,c.normalized_name,'') RETURNING id INTO cid;
    INSERT INTO public.brain_result_concepts(owner_id,extraction_id,result_id,concept_id,recipe_version,confidence,evidence)
      VALUES(j.owner_id,j.extraction_id,j.result_id,cid,j.recipe_version,c.confidence,c.evidence);
  END LOOP;
  UPDATE public.brain_concept_jobs SET status='completed',model=p_model,processor_login=NULL,capability_digest=NULL,
    lease_expires_at=NULL,last_error=NULL,updated_at=clock_timestamp() WHERE id=j.id;
END
$$;
RESET ROLE;

ALTER TABLE public.brain_concepts DROP CONSTRAINT brain_concepts_owner_kind_name_key;

INSERT INTO public.schema_migrations(version) VALUES ('077_brain_identity_writers');
COMMIT;
