BEGIN;

-- Rollback of 083_scoped_shared_processing: restores the previous function bodies (041, 044, 052, 080).
-- Rows written while 083 was applied stay valid under the old code, including results marked verified.

SET LOCAL ROLE contexo_lease_owner;
CREATE OR REPLACE FUNCTION extraction_lease.set_status(job public.extraction_jobs,p_status text,p_stage text,p_error text)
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

CREATE OR REPLACE FUNCTION extraction_lease.finish_job(p_job uuid, p_generation bigint, p_capability bytea, p_result jsonb, p_text text, p_evidence jsonb)
 RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path TO 'pg_catalog', 'pg_temp' AS $function$
DECLARE job public.extraction_jobs; attempt uuid; result_id uuid; evidence_id uuid;
  source_url text; started_at timestamptz; extracted_at timestamptz; partial_result boolean;
BEGIN
  -- The assignment was cancelled or deleted while it ran: record what the provider charged, store nothing else.
  IF extraction_lease.record_lost_calls(p_job,p_generation,p_capability,p_evidence) THEN
    RETURN NULL;
  END IF;
  job := extraction_lease.lock_assignment(p_job,p_generation,p_capability);
  IF jsonb_typeof(p_result) IS DISTINCT FROM 'object' OR octet_length(p_result::text)>2000000
     OR octet_length(p_text)>2000000 THEN
    RAISE EXCEPTION 'Invalid extraction result' USING ERRCODE='22023';
  END IF;
  partial_result:=coalesce(p_result#>>'{extraction,status}'='partially_completed',false);
  UPDATE public.extraction_job_attempts a SET status=CASE WHEN partial_result THEN 'partial' ELSE 'completed' END,
    lease_token=NULL,lease_expires_at=NULL,finished_at=clock_timestamp(),
    error_code=CASE WHEN partial_result THEN 'partial_source_result' END
    WHERE a.job_id=job.id AND a.attempt_no=job.attempts AND a.status='running'
    RETURNING a.id,a.started_at,a.finished_at INTO STRICT attempt,started_at,extracted_at;
  IF p_evidence IS NOT NULL THEN
    IF jsonb_typeof(p_evidence) IS DISTINCT FROM 'object' OR octet_length(p_evidence::text)>65536 THEN
      RAISE EXCEPTION 'Invalid provider evidence' USING ERRCODE='22023';
    END IF;
    SELECT coalesce(v.source_url,e.source_url) INTO STRICT source_url
      FROM public.content_versions v
      JOIN public.extraction_identities e ON (e.owner_id,e.id)=(v.owner_id,job.extraction_id)
      WHERE (v.owner_id,v.item_id,v.id)=(job.owner_id,job.item_id,job.content_version_id);
    INSERT INTO public.provider_execution_evidence(owner_id,extraction_id,job_id,attempt_id,provider,
      request_record,response_record,request_at,response_at)
      VALUES(job.owner_id,job.extraction_id,job.id,attempt,'AnyAPI',jsonb_build_object('source_url',source_url),
        p_evidence || jsonb_build_object('output_sha256',encode(sha256(convert_to(p_result::text,'UTF8')),'hex'),
          'output_hash_format','postgres-jsonb-text-utf8-v1'),started_at,extracted_at)
      RETURNING id INTO evidence_id;
  END IF;
  INSERT INTO public.extraction_results(owner_id,extraction_id,input_binding_id,item_id,content_version_id,
    job_id,attempt_id,provenance_status,provider_evidence_id,outcome,data,extracted_text)
    VALUES(job.owner_id,job.extraction_id,job.input_binding_id,job.item_id,job.content_version_id,
      job.id,attempt,CASE WHEN evidence_id IS NULL THEN 'legacy_unverified' ELSE 'provider_unverified' END,
      evidence_id,CASE WHEN partial_result THEN 'partial' ELSE 'completed' END,p_result,p_text) RETURNING id INTO result_id;
  UPDATE public.item_extraction_heads h SET successful_extraction_id=job.extraction_id,
    successful_binding_id=job.input_binding_id,successful_result_id=result_id,updated_at=clock_timestamp()
    WHERE (h.owner_id,h.item_id,h.desired_binding_id)=(job.owner_id,job.item_id,job.input_binding_id);
  UPDATE public.extraction_identities e SET current_result_id=result_id,refreshed_at=clock_timestamp()
    WHERE (e.owner_id,e.id)=(job.owner_id,job.extraction_id)
      AND EXISTS (SELECT FROM public.item_extraction_heads h WHERE h.successful_result_id=result_id)
      AND NOT EXISTS (SELECT FROM public.extraction_results r WHERE r.id=e.current_result_id
          AND (r.item_id,r.content_version_id)<>(job.item_id,job.content_version_id)
          AND NOT EXISTS (SELECT FROM public.item_anchors a WHERE a.item_id=r.item_id AND a.item_deleted));
  PERFORM extraction_lease.set_status(job,CASE WHEN partial_result THEN 'partially_completed' ELSE 'completed' END,
    'completed',CASE WHEN partial_result THEN 'partial_source_result' END);
  UPDATE public.extraction_jobs SET status='completed',scoped_capability_digest=NULL,scoped_processor_login=NULL,
    lease_expires_at=NULL,last_error=NULL,updated_at=clock_timestamp() WHERE id=job.id;
  RETURN result_id;
END
$function$;

CREATE OR REPLACE FUNCTION extraction_lease.finish_job(p_job uuid, p_generation bigint, p_capability bytea, p_result jsonb, p_text text DEFAULT NULL::text)
 RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path TO 'pg_catalog', 'pg_temp' AS $function$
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
          AND (r.item_id,r.content_version_id)<>(job.item_id,job.content_version_id)
          AND NOT EXISTS (SELECT FROM public.item_anchors a WHERE a.item_id=r.item_id AND a.item_deleted));
  PERFORM extraction_lease.set_status(job,'completed','completed',NULL);
  UPDATE public.extraction_jobs SET status='completed',scoped_capability_digest=NULL,scoped_processor_login=NULL,
    lease_expires_at=NULL,last_error=NULL,updated_at=clock_timestamp() WHERE id=job.id;
  RETURN result_id;
END
$function$;

CREATE OR REPLACE FUNCTION extraction_lease.claim_jobs(p_login name)
RETURNS TABLE(job_id uuid,generation bigint,capability bytea,expires_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE job public.extraction_jobs;
BEGIN
  IF NOT EXISTS (SELECT FROM extraction_lease.processors p JOIN pg_roles r ON r.rolname=p.login
    WHERE p.login=p_login AND r.rolcanlogin AND pg_has_role(r.oid,'contexo_processor_scope','MEMBER')) THEN
    RAISE EXCEPTION 'Processor is not registered' USING ERRCODE='42501';
  END IF;
  PERFORM 1 FROM extraction_lease.processors p WHERE p.login=p_login FOR UPDATE;
  IF NOT FOUND OR EXISTS (
    SELECT FROM public.extraction_jobs j WHERE j.processing_mode='scoped' AND j.status='running'
      AND j.scoped_processor_login=p_login AND j.lease_expires_at>clock_timestamp()
  ) THEN RETURN; END IF;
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

CREATE OR REPLACE FUNCTION extraction_lease.queue_derivation(p_result uuid)
RETURNS void LANGUAGE sql SET search_path=pg_catalog,pg_temp AS $$
  INSERT INTO public.content_derivation_jobs(owner_id,extraction_id,result_id,item_id)
  SELECT r.owner_id,r.extraction_id,r.id,r.item_id FROM public.extraction_results r
  WHERE r.id=p_result AND EXISTS(SELECT FROM public.space_saved_items m
    WHERE (m.owner_id,m.item_id)=(r.owner_id,r.item_id))
  ON CONFLICT(owner_id,result_id) DO UPDATE SET status='pending',attempts=0,available_at=clock_timestamp(),
    last_error=NULL,updated_at=clock_timestamp()
  WHERE content_derivation_jobs.status='cancelled'
$$;

CREATE OR REPLACE FUNCTION extraction_lease.cancel_derivation()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
  UPDATE public.content_derivation_jobs j SET status='cancelled',processor_login=NULL,capability_digest=NULL,
    lease_expires_at=NULL,last_error='no_space_membership',updated_at=clock_timestamp()
  WHERE (j.owner_id,j.item_id)=(OLD.owner_id,OLD.item_id) AND j.status IN ('pending','running')
    AND NOT EXISTS (SELECT FROM public.space_saved_items m WHERE (m.owner_id,m.item_id)=(j.owner_id,j.item_id));
  RETURN OLD;
END
$$;

CREATE OR REPLACE FUNCTION extraction_lease.requeue_hierarchical_derivation(p_result uuid)
 RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path TO 'pg_catalog', 'pg_temp' AS $function$
BEGIN
  INSERT INTO public.content_derivation_jobs(owner_id,extraction_id,result_id,item_id)
  SELECT r.owner_id,r.extraction_id,r.id,coalesce(j.item_id,r.item_id)
  FROM public.extraction_results r
  LEFT JOIN public.content_derivation_jobs j ON (j.owner_id,j.result_id)=(r.owner_id,r.id)
  WHERE r.id=p_result AND r.owner_id=public.app_current_owner_id()
    AND EXISTS(SELECT FROM public.space_saved_items m WHERE (m.owner_id,m.item_id)=(r.owner_id,coalesce(j.item_id,r.item_id)))
  ON CONFLICT(owner_id,result_id) DO UPDATE SET status='pending',stage='chunking',chunk_set_id=NULL,
    attempts=0,last_error=NULL,available_at=clock_timestamp(),updated_at=clock_timestamp()
    WHERE content_derivation_jobs.status IN ('completed','skipped','cancelled','dead');
  RETURN FOUND;
END
$function$;

CREATE OR REPLACE FUNCTION extraction_lease.claim_derivation()
RETURNS TABLE(job_id uuid,generation bigint,capability bytea)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.content_derivation_jobs;
BEGIN
  SELECT d.* INTO j FROM public.content_derivation_jobs d
  WHERE ((d.status='pending' AND d.available_at<=clock_timestamp()) OR
    (d.status='running' AND d.lease_expires_at<=clock_timestamp()))
    AND EXISTS(SELECT FROM public.space_saved_items m WHERE (m.owner_id,m.item_id)=(d.owner_id,d.item_id))
  ORDER BY d.created_at,d.id FOR UPDATE SKIP LOCKED LIMIT 1;
  IF NOT FOUND THEN RETURN; END IF;
  IF j.attempts>=5 THEN
    UPDATE public.content_derivation_jobs SET status='dead',processor_login=NULL,capability_digest=NULL,
      lease_expires_at=NULL,last_error='retry_limit',updated_at=clock_timestamp() WHERE id=j.id;
    RETURN;
  END IF;
  job_id:=j.id; generation:=j.generation+1; capability:=public.gen_random_bytes(32);
  UPDATE public.content_derivation_jobs SET status='running',attempts=j.attempts+1,generation=claim_derivation.generation,
    processor_login=session_user,capability_digest=extraction_lease.capability_hash(j.id,claim_derivation.generation,session_user,capability),
    lease_expires_at=clock_timestamp()+interval '2 minutes',updated_at=clock_timestamp() WHERE id=j.id;
  RETURN NEXT;
END
$$;

DROP FUNCTION extraction_lease.result_provenance(public.extraction_jobs,jsonb);
DROP FUNCTION extraction_lease.share_result(public.extraction_jobs,uuid);
DROP FUNCTION extraction_lease.derivation_holder(uuid,uuid);
RESET ROLE;
DELETE FROM public.schema_migrations WHERE version='083_scoped_shared_processing';
COMMIT;
