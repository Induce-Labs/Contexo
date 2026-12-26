BEGIN;

-- Reverses 075. Refuses once shadow jobs or associations exist, so nothing is silently lost.
DO $$
BEGIN
  IF EXISTS (SELECT FROM public.schema_migrations WHERE version IN ('077_brain_identity_writers')) THEN
    RAISE EXCEPTION 'Roll back 077 before 075';
  END IF;
END
$$;

DO $$
BEGIN
  IF EXISTS (SELECT FROM public.brain_concept_jobs WHERE recipe_version<>'brain-v1')
     OR EXISTS (SELECT FROM public.brain_result_concepts WHERE recipe_version<>'brain-v1') THEN
    RAISE EXCEPTION 'Shadow jobs or associations exist; refusing to roll back 075';
  END IF;
END
$$;

SET LOCAL ROLE contexo_lease_owner;
DROP FUNCTION extraction_lease.enqueue_brain_shadow(uuid,uuid),extraction_lease.claim_brain_shadow(),
  extraction_lease.finish_brain_shadow(uuid,bigint,bytea,text,jsonb);

CREATE OR REPLACE FUNCTION extraction_lease.brain_selected(p_owner uuid,p_result uuid)
RETURNS boolean LANGUAGE sql STABLE SET search_path=pg_catalog,pg_temp AS $$
  SELECT EXISTS(SELECT FROM public.space_item_extraction_states s
    JOIN public.space_saved_items m ON (m.owner_id,m.space_id,m.item_id)=(s.owner_id,s.space_id,s.item_id)
    JOIN public.extraction_identities e ON (e.owner_id,e.id)=(s.owner_id,s.extraction_id)
    WHERE s.owner_id=p_owner AND coalesce(s.pinned_result_id,e.current_result_id)=p_result)
$$;

CREATE OR REPLACE FUNCTION extraction_lease.reconcile_brain(p_owner uuid,p_extraction uuid)
RETURNS void LANGUAGE sql SET search_path=pg_catalog,pg_temp AS $$
  INSERT INTO public.brain_concept_jobs(owner_id,extraction_id,result_id)
  SELECT r.owner_id,r.extraction_id,r.id FROM public.extraction_results r
  WHERE (r.owner_id,r.extraction_id)=(p_owner,p_extraction)
    AND extraction_lease.brain_selected(r.owner_id,r.id)
  ON CONFLICT(owner_id,result_id,recipe_version) DO UPDATE SET status='pending',attempts=0,
    available_at=clock_timestamp(),last_error=NULL,updated_at=clock_timestamp()
  WHERE brain_concept_jobs.status='cancelled';
  UPDATE public.brain_concept_jobs j SET status='cancelled',processor_login=NULL,capability_digest=NULL,
    lease_expires_at=NULL,last_error='not_selected',updated_at=clock_timestamp()
  WHERE (j.owner_id,j.extraction_id)=(p_owner,p_extraction) AND j.status IN ('pending','running')
    AND NOT extraction_lease.brain_selected(j.owner_id,j.result_id)
$$;

CREATE OR REPLACE FUNCTION extraction_lease.claim_brain()
RETURNS TABLE(job_id uuid,generation bigint,capability bytea)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.brain_concept_jobs;
BEGIN
  SELECT d.* INTO j FROM public.brain_concept_jobs d
  WHERE ((d.status='pending' AND d.available_at<=clock_timestamp()) OR
    (d.status='running' AND d.lease_expires_at<=clock_timestamp()))
    AND extraction_lease.brain_selected(d.owner_id,d.result_id)
  ORDER BY d.created_at,d.id FOR UPDATE SKIP LOCKED LIMIT 1;
  IF NOT FOUND THEN RETURN; END IF;
  IF j.attempts>=3 THEN
    UPDATE public.brain_concept_jobs SET status='dead',processor_login=NULL,capability_digest=NULL,
      lease_expires_at=NULL,last_error='retry_limit',updated_at=clock_timestamp() WHERE id=j.id;
    RETURN;
  END IF;
  job_id:=j.id; generation:=j.generation+1; capability:=public.gen_random_bytes(32);
  UPDATE public.brain_concept_jobs SET status='running',attempts=j.attempts+1,generation=claim_brain.generation,
    processor_login=session_user,capability_digest=extraction_lease.capability_hash(j.id,claim_brain.generation,session_user,capability),
    lease_expires_at=clock_timestamp()+interval '3 minutes',updated_at=clock_timestamp() WHERE id=j.id;
  RETURN NEXT;
END
$$;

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

DELETE FROM public.schema_migrations WHERE version='075_brain_shadow_write_path';
DO $$
BEGIN
  IF to_regclass('public.schema_migration_artifacts') IS NOT NULL THEN
    DELETE FROM public.schema_migration_artifacts WHERE version='075_brain_shadow_write_path';
  END IF;
END
$$;
COMMIT;
