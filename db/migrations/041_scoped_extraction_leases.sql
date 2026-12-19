BEGIN;

CREATE ROLE contexo_lease_owner NOLOGIN NOINHERIT;
CREATE ROLE contexo_dispatch_scope NOLOGIN;
CREATE ROLE contexo_processor_scope NOLOGIN;
GRANT contexo_lease_owner TO CURRENT_USER;
CREATE SCHEMA extraction_lease AUTHORIZATION contexo_lease_owner;
REVOKE ALL ON SCHEMA extraction_lease FROM PUBLIC;
GRANT USAGE ON SCHEMA extraction_lease TO contexo_dispatch_scope, contexo_processor_scope;
ALTER TABLE public.extraction_jobs
  DROP CONSTRAINT extraction_jobs_scoped_capability_inactive,
  DROP CONSTRAINT extraction_jobs_mode_inactive,
  ADD CONSTRAINT extraction_jobs_mode CHECK (processing_mode IN ('legacy','scoped')),
  ADD CONSTRAINT extraction_jobs_capability CHECK (
    (processing_mode = 'legacy' AND scoped_capability_digest IS NULL AND scoped_processor_login IS NULL)
    OR (processing_mode = 'scoped' AND lease_token IS NULL AND (
      (status = 'running' AND scoped_capability_digest IS NOT NULL AND octet_length(scoped_capability_digest)=32
        AND scoped_processor_login IS NOT NULL AND lease_expires_at IS NOT NULL)
      OR (status <> 'running' AND scoped_capability_digest IS NULL AND scoped_processor_login IS NULL))));
CREATE POLICY scoped_jobs_hidden_from_legacy ON public.extraction_jobs AS RESTRICTIVE TO contexo_worker
  USING (processing_mode='legacy') WITH CHECK (processing_mode='legacy');

GRANT USAGE ON SCHEMA public TO contexo_lease_owner;
GRANT SELECT ON public.extraction_jobs, public.extraction_job_attempts, public.extraction_identities,
  public.content_versions, public.item_extraction_heads, public.space_item_extraction_states, public.extraction_results TO contexo_lease_owner;
GRANT UPDATE (status, attempts, lease_generation, lease_expires_at, scoped_capability_digest, scoped_processor_login, updated_at, available_at, last_error)
  ON public.extraction_jobs TO contexo_lease_owner;
GRANT INSERT ON public.extraction_job_attempts, public.extraction_results TO contexo_lease_owner;
GRANT UPDATE (status, lease_token, lease_expires_at, finished_at, error_code) ON public.extraction_job_attempts TO contexo_lease_owner;
GRANT UPDATE (status, stage, last_error, current_result_id, refreshed_at, updated_at)
  ON public.extraction_identities TO contexo_lease_owner;
GRANT UPDATE (status, stage, last_error, extracted_at, updated_at)
  ON public.space_item_extraction_states TO contexo_lease_owner;
GRANT UPDATE (successful_extraction_id, successful_binding_id, successful_result_id, updated_at)
  ON public.item_extraction_heads TO contexo_lease_owner;
GRANT SELECT ON public.extraction_input_bindings TO contexo_lease_owner;
CREATE POLICY scoped_lease_access ON public.extraction_jobs TO contexo_lease_owner USING (true) WITH CHECK (true);
CREATE POLICY scoped_lease_access ON public.extraction_job_attempts TO contexo_lease_owner USING (true) WITH CHECK (true);
CREATE POLICY scoped_lease_access ON public.extraction_identities TO contexo_lease_owner USING (true) WITH CHECK (true);
CREATE POLICY scoped_lease_access ON public.content_versions TO contexo_lease_owner USING (true) WITH CHECK (true);
CREATE POLICY scoped_lease_access ON public.item_extraction_heads TO contexo_lease_owner USING (true) WITH CHECK (true);
CREATE POLICY scoped_lease_access ON public.space_item_extraction_states TO contexo_lease_owner USING (true) WITH CHECK (true);
CREATE POLICY scoped_lease_access ON public.extraction_results TO contexo_lease_owner USING (true) WITH CHECK (true);
CREATE POLICY scoped_lease_access ON public.extraction_input_bindings TO contexo_lease_owner USING (true) WITH CHECK (true);
SET LOCAL ROLE contexo_lease_owner;
CREATE TABLE extraction_lease.processors (login name PRIMARY KEY);
CREATE FUNCTION extraction_lease.capability_hash(job_id uuid, generation bigint, login name, capability bytea)
RETURNS bytea LANGUAGE sql IMMUTABLE STRICT SET search_path = pg_catalog, pg_temp AS $$
  SELECT sha256(uuid_send(job_id) || int8send(generation) || convert_to(login::text,'UTF8') || capability)
$$;

CREATE FUNCTION extraction_lease.lock_assignment(p_job uuid, p_generation bigint, p_capability bytea)
RETURNS public.extraction_jobs LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE job public.extraction_jobs;
BEGIN
  SELECT j.* INTO job FROM public.extraction_jobs j WHERE j.id=p_job AND j.processing_mode='scoped'
    AND j.status='running' AND j.scoped_processor_login=session_user AND j.lease_generation=p_generation
    AND octet_length(p_capability)=32
    AND j.scoped_capability_digest=extraction_lease.capability_hash(p_job,p_generation,session_user,p_capability)
    FOR UPDATE;
  IF NOT FOUND OR job.lease_expires_at <= clock_timestamp()
     OR NOT EXISTS (SELECT FROM extraction_lease.processors p WHERE p.login=session_user) THEN
    RAISE EXCEPTION 'Invalid or expired extraction assignment' USING ERRCODE='42501';
  END IF;
  RETURN job;
END
$$;

CREATE FUNCTION extraction_lease.claim_jobs(p_login name)
RETURNS TABLE(job_id uuid,generation bigint,capability bytea,expires_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE job public.extraction_jobs;
BEGIN
  IF NOT EXISTS (SELECT FROM extraction_lease.processors p JOIN pg_roles r ON r.rolname=p.login
    WHERE p.login=p_login AND r.rolcanlogin AND pg_has_role(r.oid,'contexo_processor_scope','MEMBER')) THEN
    RAISE EXCEPTION 'Processor is not registered' USING ERRCODE='42501';
  END IF;
  SELECT j.* INTO job FROM public.extraction_jobs j
    WHERE j.processing_mode='scoped'
      AND ((j.status='pending' AND j.available_at<=clock_timestamp())
        OR (j.status='running' AND j.lease_expires_at<=clock_timestamp()))
    ORDER BY j.created_at,j.id FOR UPDATE SKIP LOCKED LIMIT 1;
  IF NOT FOUND THEN RETURN; END IF;
  UPDATE public.extraction_job_attempts a SET status='abandoned',lease_token=NULL,lease_expires_at=NULL,
    finished_at=clock_timestamp(),error_code='lease_expired' WHERE a.job_id=job.id AND a.status='running';
  IF job.attempts>=5 THEN
    UPDATE public.extraction_jobs SET status='dead',scoped_capability_digest=NULL,scoped_processor_login=NULL,
      lease_expires_at=NULL,last_error='lease_expired',updated_at=clock_timestamp() WHERE id=job.id;
    RETURN;
  END IF;
  job_id := job.id;
  generation := job.lease_generation+1;
  capability := public.gen_random_bytes(32);
  expires_at := clock_timestamp()+interval '10 minutes';
  UPDATE public.extraction_jobs SET status='running', attempts=job.attempts+1,lease_generation=generation,
    scoped_processor_login=p_login,scoped_capability_digest=extraction_lease.capability_hash(job.id,generation,p_login,capability),
    lease_expires_at=expires_at,updated_at=clock_timestamp() WHERE id=job.id;
  -- This UUID satisfies the historical attempt constraint. It is independent
  -- of the authorization capability and never authorizes scoped operations.
  INSERT INTO public.extraction_job_attempts(owner_id,extraction_id,job_id,attempt_no,status,lease_token,lease_expires_at)
    VALUES(job.owner_id,job.extraction_id,job.id,job.attempts+1,'running',gen_random_uuid(),expires_at);
  RETURN NEXT;
END
$$;

CREATE FUNCTION extraction_lease.get_extraction_inputs(p_job uuid,p_generation bigint,p_capability bytea)
RETURNS TABLE(extraction_type text,source_url text,content_version_id uuid,input_manifest_id uuid)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE job public.extraction_jobs;
BEGIN
  job := extraction_lease.lock_assignment(p_job,p_generation,p_capability);
  RETURN QUERY SELECT e.extraction_type,coalesce(v.source_url,e.source_url),v.id,v.input_manifest_id
    FROM public.extraction_input_bindings b
    JOIN public.content_versions v ON (v.owner_id,v.item_id,v.id)=(b.owner_id,b.item_id,b.content_version_id)
    JOIN public.extraction_identities e ON (e.owner_id,e.id)=(b.owner_id,b.extraction_id)
    WHERE (b.owner_id,b.id,b.extraction_id,b.item_id,b.content_version_id)=
          (job.owner_id,job.input_binding_id,job.extraction_id,job.item_id,job.content_version_id);
END
$$;

CREATE FUNCTION extraction_lease.set_status(job public.extraction_jobs,p_status text,p_stage text,p_error text)
RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  UPDATE public.extraction_identities e SET status=p_status,stage=p_stage,last_error=p_error,updated_at=clock_timestamp()
    WHERE (e.owner_id,e.id)=(job.owner_id,job.extraction_id)
      AND EXISTS (SELECT FROM public.item_extraction_heads h WHERE (h.owner_id,h.item_id,h.desired_binding_id)=
        (job.owner_id,job.item_id,job.input_binding_id));
  UPDATE public.space_item_extraction_states s SET status=p_status,stage=p_stage,last_error=p_error,
    extracted_at=CASE WHEN p_status='completed' THEN clock_timestamp() ELSE s.extracted_at END,updated_at=clock_timestamp()
    WHERE (s.owner_id,s.item_id,s.extraction_id)=(job.owner_id,job.item_id,job.extraction_id)
      AND EXISTS (SELECT FROM public.item_extraction_heads h WHERE (h.owner_id,h.item_id,h.desired_binding_id)=
        (job.owner_id,job.item_id,job.input_binding_id));
END
$$;

CREATE FUNCTION extraction_lease.update_progress(p_job uuid,p_generation bigint,p_capability bytea,p_stage text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE job public.extraction_jobs;
BEGIN
  job := extraction_lease.lock_assignment(p_job,p_generation,p_capability);
  IF p_stage IS NULL OR p_stage NOT IN ('downloading_file','fetching_profile','extracting_posts',
    'processing_reels','detecting_format','extracting_text','running_ocr','structuring_content') THEN
    RAISE EXCEPTION 'Invalid extraction stage' USING ERRCODE='22023';
  END IF;
  PERFORM extraction_lease.set_status(job,'running',p_stage,NULL);
END
$$;

CREATE FUNCTION extraction_lease.renew_job_lease(p_job uuid,p_generation bigint,p_capability bytea)
RETURNS timestamptz LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE job public.extraction_jobs; deadline timestamptz;
BEGIN
  job := extraction_lease.lock_assignment(p_job,p_generation,p_capability);
  UPDATE public.extraction_job_attempts a SET lease_expires_at=least(clock_timestamp()+interval '10 minutes',a.started_at+interval '30 minutes')
    WHERE a.job_id=job.id AND a.attempt_no=job.attempts AND a.status='running'
    RETURNING a.lease_expires_at INTO STRICT deadline;
  UPDATE public.extraction_jobs SET lease_expires_at=deadline,updated_at=clock_timestamp() WHERE id=job.id;
  RETURN deadline;
END
$$;

CREATE FUNCTION extraction_lease.finish_job(p_job uuid,p_generation bigint,p_capability bytea,p_result jsonb,p_text text DEFAULT NULL)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE job public.extraction_jobs; attempt uuid; result_id uuid;
BEGIN
  job := extraction_lease.lock_assignment(p_job,p_generation,p_capability);
  IF jsonb_typeof(p_result) IS DISTINCT FROM 'object' OR octet_length(p_result::text)>2000000
     OR octet_length(p_text)>2000000 THEN
    RAISE EXCEPTION 'Invalid extraction result' USING ERRCODE='22023';
  END IF;
  UPDATE public.extraction_job_attempts a SET status='completed',lease_token=NULL,lease_expires_at=NULL,finished_at=clock_timestamp()
    WHERE a.job_id=job.id AND a.attempt_no=job.attempts AND a.status='running' RETURNING a.id INTO STRICT attempt;
  INSERT INTO public.extraction_results(owner_id,extraction_id,input_binding_id,item_id,content_version_id,
    job_id,attempt_id,provenance_status,outcome,data,extracted_text)
    VALUES(job.owner_id,job.extraction_id,job.input_binding_id,job.item_id,job.content_version_id,
      job.id,attempt,'legacy_unverified','completed',p_result,p_text) RETURNING id INTO result_id;
  UPDATE public.item_extraction_heads h SET successful_extraction_id=job.extraction_id,
    successful_binding_id=job.input_binding_id,successful_result_id=result_id,updated_at=clock_timestamp()
    WHERE (h.owner_id,h.item_id,h.desired_binding_id)=(job.owner_id,job.item_id,job.input_binding_id);
  UPDATE public.extraction_identities e SET current_result_id=result_id,refreshed_at=clock_timestamp()
    WHERE (e.owner_id,e.id)=(job.owner_id,job.extraction_id)
      AND EXISTS (SELECT FROM public.item_extraction_heads h WHERE h.successful_result_id=result_id)
      AND NOT EXISTS (SELECT FROM public.extraction_results r WHERE r.id=e.current_result_id
          AND (r.item_id,r.content_version_id)<>(job.item_id,job.content_version_id));
  PERFORM extraction_lease.set_status(job,'completed','completed',NULL);
  UPDATE public.extraction_jobs SET status='completed',scoped_capability_digest=NULL,scoped_processor_login=NULL,
    lease_expires_at=NULL,last_error=NULL,updated_at=clock_timestamp() WHERE id=job.id;
  RETURN result_id;
END
$$;

CREATE FUNCTION extraction_lease.fail_job(p_job uuid,p_generation bigint,p_capability bytea,p_retry boolean)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE job public.extraction_jobs; next_status text;
BEGIN
  job := extraction_lease.lock_assignment(p_job,p_generation,p_capability);
  next_status := CASE WHEN p_retry AND job.attempts<5 THEN 'pending' ELSE 'dead' END;
  UPDATE public.extraction_job_attempts a SET status='failed',lease_token=NULL,lease_expires_at=NULL,
    finished_at=clock_timestamp(),error_code='scoped_extraction_failed'
    WHERE a.job_id=job.id AND a.attempt_no=job.attempts AND a.status='running';
  PERFORM extraction_lease.set_status(job,'failed','failed','scoped_extraction_failed');
  UPDATE public.extraction_jobs SET status=next_status,available_at=clock_timestamp()+make_interval(secs=>least(3600,power(2,job.attempts)::int*30)),
    scoped_capability_digest=NULL,scoped_processor_login=NULL,lease_expires_at=NULL,last_error='scoped_extraction_failed',
    updated_at=clock_timestamp() WHERE id=job.id;
  RETURN next_status;
END
$$;
REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA extraction_lease FROM PUBLIC;
GRANT EXECUTE ON FUNCTION extraction_lease.claim_jobs(name) TO contexo_dispatch_scope;
GRANT EXECUTE ON FUNCTION extraction_lease.get_extraction_inputs(uuid,bigint,bytea),
  extraction_lease.update_progress(uuid,bigint,bytea,text), extraction_lease.renew_job_lease(uuid,bigint,bytea),
  extraction_lease.finish_job(uuid,bigint,bytea,jsonb,text), extraction_lease.fail_job(uuid,bigint,bytea,boolean)
  TO contexo_processor_scope;
RESET ROLE;
INSERT INTO public.schema_migrations(version) VALUES ('041_scoped_extraction_leases');

COMMIT;
