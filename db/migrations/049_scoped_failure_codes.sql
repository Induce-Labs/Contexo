BEGIN;
SET LOCAL ROLE contexo_lease_owner;

CREATE FUNCTION extraction_lease.fail_job(p_job uuid,p_generation bigint,p_capability bytea,p_retry boolean,p_error text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE job public.extraction_jobs; next_status text;
BEGIN
  job := extraction_lease.lock_assignment(p_job,p_generation,p_capability);
  IF p_error IS NULL OR p_error NOT IN ('storage_download_failed','storage_integrity_failed',
      'provider_request_failed','provider_or_input_unavailable','scoped_extraction_failed') THEN
    RAISE EXCEPTION 'Invalid extraction error code' USING ERRCODE='22023';
  END IF;
  next_status := CASE WHEN p_retry AND job.attempts<5 THEN 'pending' ELSE 'dead' END;
  UPDATE public.extraction_job_attempts a SET status='failed',lease_token=NULL,lease_expires_at=NULL,
    finished_at=clock_timestamp(),error_code=p_error
    WHERE a.job_id=job.id AND a.attempt_no=job.attempts AND a.status='running';
  PERFORM extraction_lease.set_status(job,
    CASE WHEN next_status='pending' THEN 'pending' ELSE 'failed' END,
    CASE WHEN next_status='pending' THEN 'queued' ELSE 'failed' END,p_error);
  UPDATE public.extraction_jobs SET status=next_status,
    available_at=clock_timestamp()+make_interval(secs=>least(3600,power(2,job.attempts)::int*30)),
    scoped_capability_digest=NULL,scoped_processor_login=NULL,lease_expires_at=NULL,last_error=p_error,
    updated_at=clock_timestamp() WHERE id=job.id;
  RETURN next_status;
END
$$;

CREATE OR REPLACE FUNCTION extraction_lease.fail_job(p_job uuid,p_generation bigint,p_capability bytea,p_retry boolean)
RETURNS text LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT extraction_lease.fail_job(p_job,p_generation,p_capability,p_retry,'scoped_extraction_failed');
$$;
REVOKE EXECUTE ON FUNCTION extraction_lease.fail_job(uuid,bigint,bytea,boolean,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION extraction_lease.fail_job(uuid,bigint,bytea,boolean,text) TO contexo_processor_scope;
RESET ROLE;
INSERT INTO public.schema_migrations(version) VALUES ('049_scoped_failure_codes');
COMMIT;
