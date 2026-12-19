BEGIN;

GRANT SELECT ON public.space_saved_items TO contexo_lease_owner;
GRANT UPDATE (lease_token) ON public.extraction_jobs TO contexo_lease_owner;
CREATE POLICY scoped_lease_membership_read ON public.space_saved_items
  FOR SELECT TO contexo_lease_owner USING (true);

SET LOCAL ROLE contexo_lease_owner;
CREATE FUNCTION extraction_lease.cancel_unreferenced_job()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE job public.extraction_jobs;
BEGIN
  -- Serialize membership changes for this item. A shared identity remains
  -- active while another saved item still uses it in a Space.
  IF EXISTS (SELECT FROM public.space_saved_items m
             WHERE m.owner_id=OLD.owner_id AND m.item_id=OLD.item_id) THEN
    RETURN OLD;
  END IF;

  FOR job IN
    SELECT j.* FROM public.extraction_jobs j
    WHERE j.owner_id=OLD.owner_id AND j.status IN ('pending','running')
      AND EXISTS (SELECT FROM public.extraction_input_bindings b
        WHERE b.owner_id=OLD.owner_id AND b.item_id=OLD.item_id AND b.extraction_id=j.extraction_id)
    ORDER BY j.id FOR UPDATE
  LOOP
    IF EXISTS (SELECT FROM public.space_saved_items m
      WHERE m.owner_id=job.owner_id AND m.item_id=job.item_id)
      OR EXISTS (SELECT FROM public.space_item_extraction_states s
        JOIN public.space_saved_items m ON (m.owner_id,m.space_id,m.item_id)=(s.owner_id,s.space_id,s.item_id)
        WHERE s.owner_id=job.owner_id AND s.extraction_id=job.extraction_id) THEN
      CONTINUE;
    END IF;
    UPDATE public.extraction_job_attempts
      SET status='cancelled',lease_token=NULL,lease_expires_at=NULL,
          finished_at=clock_timestamp(),error_code='no_space_membership'
      WHERE job_id=job.id AND status='running';
    UPDATE public.extraction_jobs
      SET status='dead',lease_token=NULL,lease_expires_at=NULL,
          scoped_capability_digest=NULL,scoped_processor_login=NULL,
          last_error='no_space_membership',updated_at=clock_timestamp()
      WHERE id=job.id;
    UPDATE public.extraction_identities
      SET status=CASE WHEN current_result_id IS NULL THEN 'failed'
                      WHEN EXISTS (SELECT FROM public.extraction_results r WHERE r.id=current_result_id AND r.outcome='partial')
                      THEN 'partially_completed' ELSE 'completed' END,
          stage=CASE WHEN current_result_id IS NULL THEN 'failed' ELSE 'completed' END,
          last_error='no_space_membership',updated_at=clock_timestamp()
      WHERE owner_id=job.owner_id AND id=job.extraction_id;
  END LOOP;
  RETURN OLD;
END
$$;
REVOKE ALL ON FUNCTION extraction_lease.cancel_unreferenced_job() FROM PUBLIC;

CREATE FUNCTION extraction_lease.lock_membership_change()
RETURNS trigger LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended(
    CASE WHEN TG_OP='DELETE' THEN OLD.item_id::text ELSE NEW.item_id::text END, 0));
  IF TG_OP='DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END
$$;
REVOKE ALL ON FUNCTION extraction_lease.lock_membership_change() FROM PUBLIC;
RESET ROLE;

CREATE TRIGGER extraction_membership_lock
  BEFORE INSERT OR DELETE ON public.space_saved_items
  FOR EACH ROW EXECUTE FUNCTION extraction_lease.lock_membership_change();
CREATE TRIGGER cancel_unreferenced_extraction
  AFTER DELETE ON public.space_saved_items
  FOR EACH ROW EXECUTE FUNCTION extraction_lease.cancel_unreferenced_job();

INSERT INTO public.schema_migrations(version) VALUES ('050_cancel_unreferenced_extractions');
COMMIT;
