BEGIN;
SET LOCAL ROLE contexo_lease_owner;
CREATE OR REPLACE FUNCTION extraction_lease.finish_job(p_job uuid,p_generation bigint,p_capability bytea,p_result jsonb,p_text text,p_evidence jsonb)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE job public.extraction_jobs; attempt uuid; result_id uuid; evidence_id uuid;
  source_url text; started_at timestamptz; extracted_at timestamptz; partial_result boolean;
BEGIN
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
          AND (r.item_id,r.content_version_id)<>(job.item_id,job.content_version_id));
  PERFORM extraction_lease.set_status(job,CASE WHEN partial_result THEN 'partially_completed' ELSE 'completed' END,
    'completed',CASE WHEN partial_result THEN 'partial_source_result' END);
  UPDATE public.extraction_jobs SET status='completed',scoped_capability_digest=NULL,scoped_processor_login=NULL,
    lease_expires_at=NULL,last_error=NULL,updated_at=clock_timestamp() WHERE id=job.id;
  RETURN result_id;
END
$$;
RESET ROLE;
INSERT INTO public.schema_migrations(version) VALUES ('056_scoped_partial_source_results');
COMMIT;
