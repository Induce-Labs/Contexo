BEGIN;
SET LOCAL ROLE contexo_lease_owner;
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
RESET ROLE;
INSERT INTO public.schema_migrations(version) VALUES ('044_scoped_processor_capacity');
COMMIT;
