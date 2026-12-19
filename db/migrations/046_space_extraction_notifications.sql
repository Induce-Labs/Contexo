BEGIN;
CREATE FUNCTION public.notify_space_extraction_change()
RETURNS trigger LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_notify('contexo_extraction_changed', '');
  RETURN NULL;
END
$$;
REVOKE EXECUTE ON FUNCTION public.notify_space_extraction_change() FROM PUBLIC;

CREATE TRIGGER notify_space_extraction_change
AFTER INSERT OR UPDATE OR DELETE ON public.space_item_extraction_states
FOR EACH STATEMENT EXECUTE FUNCTION public.notify_space_extraction_change();

INSERT INTO public.schema_migrations(version) VALUES ('046_space_extraction_notifications');
COMMIT;
