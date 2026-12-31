-- Identical files in scoped processing: every copy gets the shared result and status.
-- Deploy the matching API first. Rollback: db/rollbacks/083_scoped_shared_processing.sql
BEGIN;

SET LOCAL ROLE contexo_lease_owner;
-- May a result be shared with other items? Only if the processor states it read exactly the stored object the
-- shared identity was fingerprinted from (input_reference, written after its hash check). The database cannot
-- check the bytes itself. A stored file without a matching statement is rejected, not marked verified.
CREATE FUNCTION extraction_lease.result_provenance(job public.extraction_jobs,p_result jsonb)
RETURNS text LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE stored record;
BEGIN
  SELECT o.content_hash,o.byte_size INTO stored
    FROM public.extraction_identities e
    JOIN public.content_versions v ON v.owner_id=e.owner_id
    JOIN public.input_manifests m ON m.owner_id=v.owner_id AND m.id=v.input_manifest_id
    JOIN public.input_objects o ON o.owner_id=m.owner_id AND o.manifest_id=m.id
    WHERE e.owner_id=job.owner_id AND e.id=job.extraction_id AND e.reuse_eligible AND e.provenance_status='verified'
      AND v.item_id=job.item_id AND v.id=job.content_version_id AND v.provenance_status='verified'
      AND m.finalized_at IS NOT NULL AND m.fingerprint_algorithm=e.fingerprint_algorithm
      AND m.input_fingerprint=e.input_fingerprint AND o.ordinal=0
      AND o.storage_provider='neon_object_storage' AND lower(o.hash_algorithm)='sha256';
  -- No stored object (saved text, captured images, web pages): never verified here.
  IF NOT FOUND THEN RETURN 'legacy_unverified'; END IF;
  IF (p_result#>>'{document,metadata,input_reference,content_version_id}') IS DISTINCT FROM job.content_version_id::text
     OR lower(p_result#>>'{document,metadata,input_reference,sha256}') IS DISTINCT FROM lower(stored.content_hash)
     OR (p_result#>>'{document,metadata,input_reference,byte_size}') IS DISTINCT FROM stored.byte_size::text THEN
    RAISE EXCEPTION 'Extraction result does not match the stored input' USING ERRCODE='22023';
  END IF;
  RETURN 'verified';
END
$$;

-- Point every other item waiting on this extraction at the shared result. The head trigger re-checks
-- that both inputs are verified and identical.
CREATE FUNCTION extraction_lease.share_result(job public.extraction_jobs,p_result uuid)
RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  UPDATE public.item_extraction_heads h SET successful_extraction_id=job.extraction_id,
    successful_binding_id=h.desired_binding_id,successful_result_id=p_result,updated_at=clock_timestamp()
  FROM public.extraction_input_bindings b
  WHERE h.owner_id=job.owner_id AND h.item_id<>job.item_id
    AND (b.owner_id,b.id,b.extraction_id)=(h.owner_id,h.desired_binding_id,job.extraction_id)
    AND EXISTS (SELECT FROM public.extraction_identities e
      WHERE (e.owner_id,e.id,e.current_result_id)=(job.owner_id,job.extraction_id,p_result) AND e.reuse_eligible)
    AND EXISTS (SELECT FROM public.extraction_results r WHERE r.id=p_result AND r.provenance_status='verified');
END
$$;

CREATE OR REPLACE FUNCTION extraction_lease.set_status(job public.extraction_jobs,p_status text,p_stage text,p_error text)
RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE current_job boolean; shared boolean;
BEGIN
  -- Adding an item locks this row too, so the statements below see its Collection entry.
  PERFORM 1 FROM public.extraction_identities e
    WHERE (e.owner_id,e.id)=(job.owner_id,job.extraction_id) FOR NO KEY UPDATE;
  current_job := EXISTS (SELECT FROM public.item_extraction_heads h WHERE (h.owner_id,h.item_id,h.desired_binding_id)=
    (job.owner_id,job.item_id,job.input_binding_id));
  -- Only identical, verified inputs let several items share one identity.
  shared := EXISTS (SELECT FROM public.extraction_identities e
    WHERE (e.owner_id,e.id)=(job.owner_id,job.extraction_id) AND e.reuse_eligible);
  UPDATE public.extraction_identities e SET status=p_status,stage=p_stage,last_error=p_error,updated_at=clock_timestamp()
    WHERE (e.owner_id,e.id)=(job.owner_id,job.extraction_id)
      AND (current_job OR (shared AND EXISTS (SELECT FROM public.item_extraction_heads h
        JOIN public.extraction_input_bindings b ON (b.owner_id,b.id)=(h.owner_id,h.desired_binding_id)
        WHERE h.owner_id=job.owner_id AND h.item_id<>job.item_id AND b.extraction_id=job.extraction_id)));
  UPDATE public.space_item_extraction_states s SET status=p_status,stage=p_stage,last_error=p_error,
    extracted_at=CASE WHEN p_status='completed' THEN clock_timestamp() ELSE s.extracted_at END,updated_at=clock_timestamp()
    WHERE current_job AND (s.owner_id,s.item_id,s.extraction_id)=(job.owner_id,job.item_id,job.extraction_id);
  -- The other items. A finished entry keeps showing its text while a refresh is queued, running or failed.
  UPDATE public.space_item_extraction_states s SET status=p_status,stage=p_stage,last_error=p_error,
    extracted_at=CASE WHEN p_status IN ('completed','partially_completed') THEN clock_timestamp() ELSE s.extracted_at END,
    updated_at=clock_timestamp()
    WHERE shared AND (s.owner_id,s.extraction_id)=(job.owner_id,job.extraction_id) AND s.item_id<>job.item_id
      AND s.selection_mode='follow_latest'
      AND (p_status IN ('completed','partially_completed') OR s.status NOT IN ('completed','partially_completed'))
      AND EXISTS (SELECT FROM public.item_extraction_heads h
        JOIN public.extraction_input_bindings b ON (b.owner_id,b.id)=(h.owner_id,h.desired_binding_id)
        WHERE h.owner_id=s.owner_id AND h.item_id=s.item_id AND b.extraction_id=job.extraction_id);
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
      job.id,attempt,CASE WHEN evidence_id IS NULL THEN extraction_lease.result_provenance(job,p_result) ELSE 'provider_unverified' END,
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
  PERFORM extraction_lease.share_result(job,result_id);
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
      job.id,attempt,extraction_lease.result_provenance(job,p_result),'completed',p_result,p_text) RETURNING id INTO result_id;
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
  PERFORM extraction_lease.share_result(job,result_id);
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
    PERFORM extraction_lease.set_status(job,'failed','failed','lease_expired');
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

-- The item a shared result is indexed for: its producer while filed, else another filed item using it.
CREATE FUNCTION extraction_lease.derivation_holder(p_owner uuid,p_result uuid)
RETURNS uuid LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  SELECT c.item_id FROM (
    SELECT r.item_id,0 AS preference FROM public.extraction_results r
      JOIN public.space_saved_items m ON (m.owner_id,m.item_id)=(r.owner_id,r.item_id)
      WHERE (r.owner_id,r.id)=(p_owner,p_result)
    UNION ALL
    SELECT s.item_id,1 FROM public.extraction_results r
      JOIN public.space_item_extraction_states s ON (s.owner_id,s.extraction_id)=(r.owner_id,r.extraction_id)
        AND (s.pinned_result_id IS NULL OR s.pinned_result_id=r.id)
      JOIN public.space_saved_items m ON (m.owner_id,m.space_id,m.item_id)=(s.owner_id,s.space_id,s.item_id)
      WHERE (r.owner_id,r.id)=(p_owner,p_result)
  ) c ORDER BY c.preference,c.item_id LIMIT 1
$$;

CREATE OR REPLACE FUNCTION extraction_lease.queue_derivation(p_result uuid)
RETURNS void LANGUAGE sql SET search_path=pg_catalog,pg_temp AS $$
  INSERT INTO public.content_derivation_jobs(owner_id,extraction_id,result_id,item_id)
  SELECT r.owner_id,r.extraction_id,r.id,h.item_id FROM public.extraction_results r
  CROSS JOIN LATERAL (SELECT extraction_lease.derivation_holder(r.owner_id,r.id) AS item_id) h
  WHERE r.id=p_result AND h.item_id IS NOT NULL
  ON CONFLICT(owner_id,result_id) DO UPDATE SET item_id=EXCLUDED.item_id,
    status=CASE WHEN content_derivation_jobs.status='cancelled' THEN 'pending' ELSE content_derivation_jobs.status END,
    attempts=CASE WHEN content_derivation_jobs.status='cancelled' THEN 0 ELSE content_derivation_jobs.attempts END,
    available_at=CASE WHEN content_derivation_jobs.status='cancelled' THEN clock_timestamp() ELSE content_derivation_jobs.available_at END,
    last_error=CASE WHEN content_derivation_jobs.status='cancelled' THEN NULL ELSE content_derivation_jobs.last_error END,
    updated_at=clock_timestamp()
  WHERE content_derivation_jobs.status='cancelled'
    OR (content_derivation_jobs.status IN ('pending','running') AND NOT EXISTS (SELECT FROM public.space_saved_items m
      WHERE (m.owner_id,m.item_id)=(content_derivation_jobs.owner_id,content_derivation_jobs.item_id)))
$$;

CREATE OR REPLACE FUNCTION extraction_lease.cancel_derivation()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE affected uuid[];
BEGIN
  SELECT coalesce(array_agg(DISTINCT b.extraction_id),'{}') INTO affected FROM public.extraction_input_bindings b
    WHERE (b.owner_id,b.item_id)=(OLD.owner_id,OLD.item_id);
  -- Lock first: two copies removed at once must each see what the other did.
  PERFORM 1 FROM public.content_derivation_jobs j WHERE j.owner_id=OLD.owner_id
    AND (j.item_id=OLD.item_id OR j.extraction_id=ANY(affected)) ORDER BY j.id FOR UPDATE;
  -- Move unfinished indexing to another item that still uses the result, or cancel it.
  UPDATE public.content_derivation_jobs j SET
    item_id=coalesce(h.item_id,j.item_id),
    status=CASE WHEN h.item_id IS NULL THEN 'cancelled' ELSE j.status END,
    processor_login=CASE WHEN h.item_id IS NULL THEN NULL ELSE j.processor_login END,
    capability_digest=CASE WHEN h.item_id IS NULL THEN NULL ELSE j.capability_digest END,
    lease_expires_at=CASE WHEN h.item_id IS NULL THEN NULL ELSE j.lease_expires_at END,
    last_error=CASE WHEN h.item_id IS NULL THEN 'no_space_membership' ELSE j.last_error END,
    updated_at=clock_timestamp()
  FROM (SELECT d.id,extraction_lease.derivation_holder(d.owner_id,d.result_id) AS item_id
        FROM public.content_derivation_jobs d WHERE d.owner_id=OLD.owner_id
          AND (d.item_id=OLD.item_id OR d.extraction_id=ANY(affected)) AND d.status IN ('pending','running')
          AND NOT EXISTS (SELECT FROM public.space_saved_items m WHERE (m.owner_id,m.item_id)=(d.owner_id,d.item_id))) h
  WHERE j.id=h.id;
  RETURN OLD;
END
$$;

CREATE OR REPLACE FUNCTION extraction_lease.requeue_hierarchical_derivation(p_result uuid)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO public.content_derivation_jobs(owner_id,extraction_id,result_id,item_id)
  SELECT r.owner_id,r.extraction_id,r.id,h.item_id FROM public.extraction_results r
  CROSS JOIN LATERAL (SELECT extraction_lease.derivation_holder(r.owner_id,r.id) AS item_id) h
  WHERE r.id=p_result AND r.owner_id=public.app_current_owner_id() AND h.item_id IS NOT NULL
  ON CONFLICT(owner_id,result_id) DO UPDATE SET item_id=EXCLUDED.item_id,status='pending',stage='chunking',
    chunk_set_id=NULL,attempts=0,last_error=NULL,available_at=clock_timestamp(),updated_at=clock_timestamp()
    WHERE content_derivation_jobs.status IN ('completed','skipped','cancelled','dead');
  RETURN FOUND;
END
$$;

CREATE OR REPLACE FUNCTION extraction_lease.claim_derivation()
RETURNS TABLE(job_id uuid,generation bigint,capability bytea)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.content_derivation_jobs;
BEGIN
  -- A removal that overlapped the finishing job could not see the new indexing job: move it here.
  UPDATE public.content_derivation_jobs u SET item_id=h.item_id,updated_at=clock_timestamp()
  FROM (SELECT d.id,extraction_lease.derivation_holder(d.owner_id,d.result_id) AS item_id
        FROM public.content_derivation_jobs d
        WHERE (d.status='pending' OR (d.status='running' AND d.lease_expires_at<=clock_timestamp()))
          AND NOT EXISTS (SELECT FROM public.space_saved_items m WHERE (m.owner_id,m.item_id)=(d.owner_id,d.item_id))
        FOR UPDATE SKIP LOCKED) h
  WHERE u.id=h.id AND h.item_id IS NOT NULL;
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

REVOKE ALL ON FUNCTION extraction_lease.result_provenance(public.extraction_jobs,jsonb),
  extraction_lease.share_result(public.extraction_jobs,uuid),
  extraction_lease.derivation_holder(uuid,uuid) FROM PUBLIC;

RESET ROLE;
INSERT INTO public.schema_migrations(version) VALUES ('083_scoped_shared_processing');
COMMIT;
