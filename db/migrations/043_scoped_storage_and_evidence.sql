BEGIN;
CREATE ROLE contexo_broker_scope NOLOGIN;
GRANT USAGE ON SCHEMA extraction_lease TO contexo_broker_scope;
GRANT SELECT ON public.input_objects TO contexo_lease_owner;
GRANT INSERT ON public.provider_execution_evidence TO contexo_lease_owner;
GRANT SELECT(id) ON public.provider_execution_evidence TO contexo_lease_owner;
CREATE POLICY scoped_lease_broker_read ON public.input_objects FOR SELECT TO contexo_lease_owner USING (true);
CREATE POLICY scoped_lease_evidence ON public.provider_execution_evidence TO contexo_lease_owner USING (true) WITH CHECK (true);
SET LOCAL ROLE contexo_lease_owner;
CREATE FUNCTION extraction_lease.get_storage_input(p_job uuid,p_generation bigint,p_capability bytea,p_login name)
RETURNS TABLE(bucket text,object_key text,object_version text,mime_type text,byte_size bigint,sha256 text,remaining_seconds integer)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE job public.extraction_jobs;
BEGIN
  SELECT j.* INTO job FROM public.extraction_jobs j WHERE j.id=p_job AND j.processing_mode='scoped'
    AND j.status='running' AND j.scoped_processor_login=p_login AND j.lease_generation=p_generation
    AND octet_length(p_capability)=32
    AND j.scoped_capability_digest=extraction_lease.capability_hash(p_job,p_generation,p_login,p_capability)
    FOR UPDATE;
  IF NOT FOUND OR job.lease_expires_at<=clock_timestamp()
      OR NOT EXISTS(SELECT FROM extraction_lease.processors p WHERE p.login=p_login) THEN
    RAISE EXCEPTION 'Invalid or expired extraction assignment' USING ERRCODE='42501';
  END IF;
  RETURN QUERY SELECT o.bucket,o.object_key,o.object_version,o.mime_type,o.byte_size,o.content_hash,
    floor(extract(epoch FROM job.lease_expires_at-clock_timestamp()))::integer
    FROM public.content_versions v
    JOIN public.input_manifests m ON m.owner_id=v.owner_id AND m.id=v.input_manifest_id
    JOIN public.input_objects o ON o.owner_id=m.owner_id AND o.manifest_id=m.id
    WHERE (v.owner_id,v.item_id,v.id)=(job.owner_id,job.item_id,job.content_version_id)
      AND v.provenance_status='verified' AND m.finalized_at IS NOT NULL AND o.ordinal=0
      AND o.storage_provider='neon_object_storage' AND lower(o.hash_algorithm)='sha256';
END
$$;
CREATE FUNCTION extraction_lease.finish_job(p_job uuid,p_generation bigint,p_capability bytea,p_result jsonb,p_text text,p_evidence jsonb)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE job public.extraction_jobs; attempt uuid; result_id uuid; evidence_id uuid;
BEGIN
  job := extraction_lease.lock_assignment(p_job,p_generation,p_capability);
  IF jsonb_typeof(p_result) IS DISTINCT FROM 'object' OR octet_length(p_result::text)>2000000
     OR octet_length(p_text)>2000000 THEN
    RAISE EXCEPTION 'Invalid extraction result' USING ERRCODE='22023';
  END IF;
  UPDATE public.extraction_job_attempts a SET status='completed',lease_token=NULL,lease_expires_at=NULL,finished_at=clock_timestamp()
    WHERE a.job_id=job.id AND a.attempt_no=job.attempts AND a.status='running' RETURNING a.id INTO STRICT attempt;
  IF p_evidence IS NOT NULL THEN
    IF jsonb_typeof(p_evidence) IS DISTINCT FROM 'object' OR octet_length(p_evidence::text)>65536 THEN
      RAISE EXCEPTION 'Invalid provider evidence' USING ERRCODE='22023';
    END IF;
    INSERT INTO public.provider_execution_evidence(owner_id,extraction_id,job_id,attempt_id,provider,request_record,response_record,request_at)
      VALUES(job.owner_id,job.extraction_id,job.id,attempt,'AnyAPI','{}'::jsonb,p_evidence,clock_timestamp())
      RETURNING id INTO evidence_id;
  END IF;
  INSERT INTO public.extraction_results(owner_id,extraction_id,input_binding_id,item_id,content_version_id,
    job_id,attempt_id,provenance_status,provider_evidence_id,outcome,data,extracted_text)
    VALUES(job.owner_id,job.extraction_id,job.input_binding_id,job.item_id,job.content_version_id,
      job.id,attempt,CASE WHEN evidence_id IS NULL THEN 'legacy_unverified' ELSE 'provider_unverified' END,evidence_id,'completed',p_result,p_text) RETURNING id INTO result_id;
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
REVOKE EXECUTE ON FUNCTION extraction_lease.get_storage_input(uuid,bigint,bytea,name),
  extraction_lease.finish_job(uuid,bigint,bytea,jsonb,text,jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION extraction_lease.get_storage_input(uuid,bigint,bytea,name) TO contexo_broker_scope;
GRANT EXECUTE ON FUNCTION extraction_lease.finish_job(uuid,bigint,bytea,jsonb,text,jsonb) TO contexo_processor_scope;
RESET ROLE;
INSERT INTO public.schema_migrations(version) VALUES ('043_scoped_storage_and_evidence');
COMMIT;
