BEGIN;

CREATE FUNCTION public.route_requested_scoped_extraction()
RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
BEGIN
  IF current_setting('contexo.extraction_mode',true) = 'scoped' THEN
    NEW.processing_mode := 'scoped';
  END IF;
  RETURN NEW;
END;
$$;

CREATE TRIGGER route_requested_scoped_extraction
BEFORE INSERT ON public.extraction_jobs
FOR EACH ROW EXECUTE FUNCTION public.route_requested_scoped_extraction();

REVOKE ALL ON FUNCTION public.route_requested_scoped_extraction() FROM PUBLIC;
INSERT INTO public.schema_migrations(version) VALUES ('062_staging_scoped_job_routing');
COMMIT;
