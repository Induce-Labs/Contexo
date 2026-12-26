BEGIN;

-- Rollback of 081_brain_consent_and_spend. Stop Brain workers and revert the application code first.
-- Refuses once any spending has been recorded, so cost records are never destroyed.
-- The earlier functions have no consent check, so claiming is deliberately left revoked: it does not come back
-- until 081 is applied again or an operator grants it.

DO $$ BEGIN
  IF EXISTS (SELECT FROM public.brain_spend) THEN
    RAISE EXCEPTION 'Brain spending has been recorded; 081 cannot be rolled back';
  END IF;
END $$;

DROP TRIGGER brain_consent_stamp ON public.brain_consents;
DROP TRIGGER brain_consent_changed ON public.brain_consents;
DROP TRIGGER brain_settings_audit ON public.brain_settings;
DROP TRIGGER brain_controls_audit ON public.brain_user_controls;

SET LOCAL ROLE contexo_lease_owner;
CREATE OR REPLACE FUNCTION extraction_lease.reconcile_brain(p_owner uuid,p_extraction uuid)
RETURNS void LANGUAGE sql SET search_path=pg_catalog,pg_temp AS $$
  INSERT INTO public.brain_concept_jobs(owner_id,extraction_id,result_id)
  SELECT r.owner_id,r.extraction_id,r.id FROM public.extraction_results r
  WHERE (r.owner_id,r.extraction_id)=(p_owner,p_extraction)
    AND extraction_lease.brain_selected(r.owner_id,r.id)
  ON CONFLICT(owner_id,result_id,recipe_version) DO UPDATE SET status='pending',attempts=0,
    available_at=clock_timestamp(),last_error=NULL,updated_at=clock_timestamp()
  WHERE brain_concept_jobs.status='cancelled';
  -- Other recipes are never created here; a cancelled one reopens when its result is selected again.
  UPDATE public.brain_concept_jobs j SET status='pending',attempts=0,available_at=clock_timestamp(),
    last_error=NULL,updated_at=clock_timestamp()
  WHERE (j.owner_id,j.extraction_id)=(p_owner,p_extraction) AND j.status='cancelled'
    AND extraction_lease.brain_selected(j.owner_id,j.result_id);
  UPDATE public.brain_concept_jobs j SET status='cancelled',processor_login=NULL,capability_digest=NULL,
    lease_expires_at=NULL,last_error='not_selected',updated_at=clock_timestamp()
  WHERE (j.owner_id,j.extraction_id)=(p_owner,p_extraction) AND j.status IN ('pending','running')
    AND NOT extraction_lease.brain_selected(j.owner_id,j.result_id)
$$;

CREATE OR REPLACE FUNCTION extraction_lease.enqueue_brain_shadow(p_owner uuid,p_result uuid)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE added integer;
BEGIN
  -- One explicitly named result at a time. There is no backfill.
  INSERT INTO public.brain_concept_jobs(owner_id,extraction_id,result_id,recipe_version)
  SELECT r.owner_id,r.extraction_id,r.id,'brain-v2-shadow' FROM public.extraction_results r
  WHERE (r.owner_id,r.id)=(p_owner,p_result) AND extraction_lease.brain_selected(r.owner_id,r.id)
  ON CONFLICT(owner_id,result_id,recipe_version) DO NOTHING;
  GET DIAGNOSTICS added = ROW_COUNT;
  RETURN added=1;
END
$$;

CREATE OR REPLACE FUNCTION extraction_lease.lock_brain(p_job uuid,p_generation bigint,p_capability bytea)
RETURNS public.brain_concept_jobs LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.brain_concept_jobs;
BEGIN
  SELECT d.* INTO j FROM public.brain_concept_jobs d WHERE d.id=p_job AND d.status='running'
    AND d.processor_login=session_user AND d.generation=p_generation AND octet_length(p_capability)=32
    AND d.capability_digest=extraction_lease.capability_hash(p_job,p_generation,session_user,p_capability)
    FOR UPDATE;
  IF NOT FOUND OR j.lease_expires_at<=clock_timestamp() OR NOT extraction_lease.brain_selected(j.owner_id,j.result_id) THEN
    RAISE EXCEPTION 'Invalid or expired Brain assignment' USING ERRCODE='42501';
  END IF;
  RETURN j;
END
$$;

CREATE OR REPLACE FUNCTION extraction_lease.claim_brain()
RETURNS TABLE(job_id uuid,generation bigint,capability bytea)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.brain_concept_jobs;
BEGIN
  SELECT d.* INTO j FROM public.brain_concept_jobs d
  WHERE ((d.status='pending' AND d.available_at<=clock_timestamp()) OR
    (d.status='running' AND d.lease_expires_at<=clock_timestamp()))
    AND d.recipe_version='brain-v1' AND extraction_lease.brain_selected(d.owner_id,d.result_id)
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

CREATE OR REPLACE FUNCTION extraction_lease.claim_brain_shadow()
RETURNS TABLE(job_id uuid,generation bigint,capability bytea)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.brain_concept_jobs;
BEGIN
  SELECT d.* INTO j FROM public.brain_concept_jobs d
  WHERE ((d.status='pending' AND d.available_at<=clock_timestamp()) OR
    (d.status='running' AND d.lease_expires_at<=clock_timestamp()))
    AND d.recipe_version='brain-v2-shadow' AND extraction_lease.brain_selected(d.owner_id,d.result_id)
  ORDER BY d.created_at,d.id FOR UPDATE SKIP LOCKED LIMIT 1;
  IF NOT FOUND THEN RETURN; END IF;
  IF j.attempts>=3 THEN
    UPDATE public.brain_concept_jobs SET status='dead',processor_login=NULL,capability_digest=NULL,
      lease_expires_at=NULL,last_error='retry_limit',updated_at=clock_timestamp() WHERE id=j.id;
    RETURN;
  END IF;
  job_id:=j.id; generation:=j.generation+1; capability:=public.gen_random_bytes(32);
  UPDATE public.brain_concept_jobs SET status='running',attempts=j.attempts+1,generation=claim_brain_shadow.generation,
    processor_login=session_user,capability_digest=extraction_lease.capability_hash(j.id,claim_brain_shadow.generation,session_user,capability),
    lease_expires_at=clock_timestamp()+interval '3 minutes',updated_at=clock_timestamp() WHERE id=j.id;
  RETURN NEXT;
END
$$;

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

REVOKE EXECUTE ON FUNCTION extraction_lease.claim_brain() FROM contexo_derivation_scope,contexo_brain_development_scope;
DROP FUNCTION extraction_lease.brain_authorize(uuid,bigint,bytea,integer);
DROP FUNCTION extraction_lease.brain_settle(uuid,bytea,text,numeric,integer,integer);
DROP FUNCTION extraction_lease.brain_consent_changed();
DROP FUNCTION extraction_lease.brain_consent_stamp();
DROP FUNCTION extraction_lease.brain_config_changed();
DROP FUNCTION extraction_lease.brain_consent_id(uuid);
DROP FUNCTION extraction_lease.brain_covers(uuid,uuid);
DROP FUNCTION extraction_lease.brain_log(uuid,uuid,text,jsonb);
RESET ROLE;

REVOKE SELECT(last_error) ON public.brain_concept_jobs FROM contexo_api;
ALTER TABLE public.brain_concept_jobs DROP COLUMN consent_id;
DROP TABLE public.brain_spend;
DROP TABLE public.brain_audit;
DROP TABLE public.brain_consents;
DROP TABLE public.brain_user_controls;
DROP TABLE public.brain_settings;
DROP FUNCTION public.reject_brain_audit_change();

DELETE FROM public.schema_migrations WHERE version='081_brain_consent_and_spend';
DO $$ BEGIN
  IF to_regclass('public.schema_migration_artifacts') IS NOT NULL THEN
    DELETE FROM public.schema_migration_artifacts WHERE version='081_brain_consent_and_spend';
  END IF;
END $$;
COMMIT;
