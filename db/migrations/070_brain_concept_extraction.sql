BEGIN;

CREATE TABLE public.brain_concepts (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id uuid NOT NULL REFERENCES public.app_users(id) ON DELETE RESTRICT,
  name text NOT NULL CHECK(length(name) BETWEEN 1 AND 160),
  normalized_name text NOT NULL CHECK(length(normalized_name) BETWEEN 1 AND 160),
  description text NOT NULL CHECK(length(description)<=500),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(owner_id,id), UNIQUE(owner_id,normalized_name)
);
CREATE TABLE public.brain_result_concepts (
  owner_id uuid NOT NULL,
  extraction_id uuid NOT NULL,
  result_id uuid NOT NULL,
  concept_id uuid NOT NULL,
  recipe_version text NOT NULL,
  confidence real NOT NULL CHECK(confidence BETWEEN 0 AND 1),
  extraction_source text NOT NULL DEFAULT 'ai' CHECK(extraction_source='ai'),
  evidence jsonb NOT NULL CHECK(jsonb_typeof(evidence)='object'),
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY(owner_id,result_id,recipe_version,concept_id),
  FOREIGN KEY(owner_id,extraction_id,result_id) REFERENCES public.extraction_results(owner_id,extraction_id,id) ON DELETE RESTRICT,
  FOREIGN KEY(owner_id,concept_id) REFERENCES public.brain_concepts(owner_id,id) ON DELETE RESTRICT
);
CREATE INDEX brain_result_concepts_concept_idx ON public.brain_result_concepts(owner_id,concept_id,result_id);
CREATE TABLE public.brain_concept_jobs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id uuid NOT NULL,
  extraction_id uuid NOT NULL,
  result_id uuid NOT NULL,
  recipe_version text NOT NULL DEFAULT 'brain-v1',
  status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','running','completed','skipped','cancelled','dead')),
  attempts integer NOT NULL DEFAULT 0,
  generation bigint NOT NULL DEFAULT 0,
  processor_login name,
  capability_digest bytea,
  lease_expires_at timestamptz,
  available_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  model text,
  last_error text,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE(owner_id,result_id,recipe_version),
  FOREIGN KEY(owner_id,extraction_id,result_id) REFERENCES public.extraction_results(owner_id,extraction_id,id) ON DELETE RESTRICT,
  CHECK ((status='running' AND processor_login IS NOT NULL AND capability_digest IS NOT NULL
       AND octet_length(capability_digest)=32 AND lease_expires_at IS NOT NULL)
     OR (status<>'running' AND processor_login IS NULL AND capability_digest IS NULL AND lease_expires_at IS NULL))
);
CREATE INDEX brain_concept_jobs_ready_idx ON public.brain_concept_jobs(status,available_at,created_at);
CREATE INDEX brain_concept_jobs_extraction_idx ON public.brain_concept_jobs(owner_id,extraction_id);
ALTER TABLE public.brain_concepts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.brain_result_concepts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.brain_concept_jobs ENABLE ROW LEVEL SECURITY;
CREATE POLICY brain_concepts_owner ON public.brain_concepts FOR SELECT TO contexo_api USING(owner_id=public.app_current_owner_id());
CREATE POLICY brain_result_concepts_owner ON public.brain_result_concepts FOR SELECT TO contexo_api USING(owner_id=public.app_current_owner_id());
CREATE POLICY brain_jobs_owner ON public.brain_concept_jobs FOR SELECT TO contexo_api USING(owner_id=public.app_current_owner_id());
CREATE POLICY brain_concepts_lease ON public.brain_concepts TO contexo_lease_owner USING(true) WITH CHECK(true);
CREATE POLICY brain_associations_lease ON public.brain_result_concepts TO contexo_lease_owner USING(true) WITH CHECK(true);
CREATE POLICY brain_jobs_lease ON public.brain_concept_jobs TO contexo_lease_owner USING(true) WITH CHECK(true);
CREATE POLICY brain_staging_fence ON public.brain_concept_jobs AS RESTRICTIVE TO contexo_lease_owner USING (
  NOT EXISTS (SELECT FROM pg_catalog.pg_auth_members m JOIN pg_catalog.pg_roles marker ON marker.oid=m.roleid
    JOIN pg_catalog.pg_roles login ON login.oid=m.member WHERE marker.rolname='contexo_staging_worker'
      AND login.rolname=session_user AND NOT m.admin_option)
  OR EXISTS(SELECT FROM public.staging_worker_owners s WHERE s.owner_id=brain_concept_jobs.owner_id)
);
GRANT SELECT,INSERT ON public.brain_concepts,public.brain_result_concepts TO contexo_lease_owner;
GRANT SELECT,INSERT,UPDATE ON public.brain_concept_jobs TO contexo_lease_owner;
-- Phase 3 may expose these owner-protected tables through Space-scoped queries.
REVOKE ALL ON public.brain_concepts,public.brain_result_concepts,public.brain_concept_jobs FROM PUBLIC;

SET LOCAL ROLE contexo_lease_owner;
CREATE FUNCTION extraction_lease.brain_selected(p_owner uuid,p_result uuid)
RETURNS boolean LANGUAGE sql STABLE SET search_path=pg_catalog,pg_temp AS $$
  SELECT EXISTS(SELECT FROM public.space_item_extraction_states s
    JOIN public.space_saved_items m ON (m.owner_id,m.space_id,m.item_id)=(s.owner_id,s.space_id,s.item_id)
    JOIN public.extraction_identities e ON (e.owner_id,e.id)=(s.owner_id,s.extraction_id)
    WHERE s.owner_id=p_owner AND coalesce(s.pinned_result_id,e.current_result_id)=p_result)
$$;

CREATE FUNCTION extraction_lease.reconcile_brain(p_owner uuid,p_extraction uuid)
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
CREATE FUNCTION extraction_lease.brain_selection_changed()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
  IF TG_TABLE_NAME='extraction_identities' THEN
    PERFORM extraction_lease.reconcile_brain(NEW.owner_id,NEW.id);
  ELSE
    IF TG_OP IN ('UPDATE','DELETE') THEN
      PERFORM extraction_lease.reconcile_brain(OLD.owner_id,OLD.extraction_id);
    END IF;
    IF TG_OP IN ('INSERT','UPDATE') THEN
      PERFORM extraction_lease.reconcile_brain(NEW.owner_id,NEW.extraction_id);
    END IF;
  END IF;
  RETURN NULL;
END
$$;
CREATE FUNCTION extraction_lease.lock_brain(p_job uuid,p_generation bigint,p_capability bytea)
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
CREATE FUNCTION extraction_lease.claim_brain()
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
CREATE FUNCTION extraction_lease.brain_input(p_job uuid,p_generation bigint,p_capability bytea)
RETURNS TABLE(document jsonb,source_text text,legacy_data jsonb,source_type text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.brain_concept_jobs;
BEGIN
  j:=extraction_lease.lock_brain(p_job,p_generation,p_capability);
  RETURN QUERY SELECT r.normalized_content,r.extracted_text,
    CASE WHEN r.normalized_content IS NULL THEN r.data END,e.extraction_type
  FROM public.extraction_results r JOIN public.extraction_identities e ON (e.owner_id,e.id)=(r.owner_id,r.extraction_id)
  WHERE (r.owner_id,r.id)=(j.owner_id,j.result_id);
END
$$;
CREATE FUNCTION extraction_lease.finish_brain(p_job uuid,p_generation bigint,p_capability bytea,p_model text,p_concepts jsonb)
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
    IF c.confidence IS NULL OR c.confidence<0.7 OR c.confidence>1 OR jsonb_typeof(c.evidence) IS DISTINCT FROM 'object' THEN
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
CREATE FUNCTION extraction_lease.fail_brain(p_job uuid,p_generation bigint,p_capability bytea,p_reason text,p_delay integer DEFAULT 0)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.brain_concept_jobs;
BEGIN
  j:=extraction_lease.lock_brain(p_job,p_generation,p_capability);
  IF p_reason NOT IN ('no_text','needs_reprocessing','provider_failed','invalid_output') THEN
    RAISE EXCEPTION 'Invalid Brain failure code' USING ERRCODE='22023';
  END IF;
  UPDATE public.brain_concept_jobs SET status=CASE WHEN p_reason IN ('no_text','needs_reprocessing') THEN 'skipped'
    WHEN attempts<3 THEN 'pending' ELSE 'dead' END,processor_login=NULL,capability_digest=NULL,
    lease_expires_at=NULL,last_error=p_reason,available_at=clock_timestamp()+make_interval(secs=>greatest(30,least(3600,p_delay),30*power(2,attempts)::int)),
    updated_at=clock_timestamp() WHERE id=j.id;
END
$$;
REVOKE ALL ON FUNCTION extraction_lease.brain_selected(uuid,uuid),extraction_lease.reconcile_brain(uuid,uuid),
  extraction_lease.brain_selection_changed(),extraction_lease.lock_brain(uuid,bigint,bytea),extraction_lease.claim_brain(),
  extraction_lease.brain_input(uuid,bigint,bytea),extraction_lease.finish_brain(uuid,bigint,bytea,text,jsonb),
  extraction_lease.fail_brain(uuid,bigint,bytea,text,integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION extraction_lease.claim_brain(),extraction_lease.brain_input(uuid,bigint,bytea),
  extraction_lease.finish_brain(uuid,bigint,bytea,text,jsonb),extraction_lease.fail_brain(uuid,bigint,bytea,text,integer)
  TO contexo_derivation_scope;
RESET ROLE;
CREATE TRIGGER brain_identity_selection AFTER UPDATE OF current_result_id ON public.extraction_identities
  FOR EACH ROW WHEN (OLD.current_result_id IS DISTINCT FROM NEW.current_result_id) EXECUTE FUNCTION extraction_lease.brain_selection_changed();
CREATE TRIGGER brain_space_selection AFTER INSERT OR UPDATE OF extraction_id,pinned_result_id OR DELETE ON public.space_item_extraction_states
  FOR EACH ROW EXECUTE FUNCTION extraction_lease.brain_selection_changed();
INSERT INTO public.schema_migrations(version) VALUES ('070_brain_concept_extraction');
COMMIT;
