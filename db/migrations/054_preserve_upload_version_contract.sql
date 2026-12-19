BEGIN;

CREATE OR REPLACE FUNCTION public.record_saved_item_content_version() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE next_version integer; snapshot jsonb;
BEGIN
  IF TG_OP='INSERT' AND current_setting('app.skip_initial_content_version',true)='true' THEN
    RETURN NEW;
  END IF;
  IF TG_OP='UPDATE' AND NEW.source_url IS NOT DISTINCT FROM OLD.source_url
    AND NEW.content_type IS NOT DISTINCT FROM OLD.content_type
    AND NEW.extracted_text IS NOT DISTINCT FROM OLD.extracted_text
    AND NEW.indexed_text IS NOT DISTINCT FROM OLD.indexed_text
    AND NEW.metadata IS NOT DISTINCT FROM OLD.metadata
    AND (NEW.content_type<>'text' OR (NEW.title IS NOT DISTINCT FROM OLD.title
      AND NEW.source_section IS NOT DISTINCT FROM OLD.source_section
      AND NEW.source_domain IS NOT DISTINCT FROM OLD.source_domain)) THEN
    RETURN NEW;
  END IF;
  SELECT coalesce(max(version_no),0)+1 INTO next_version FROM public.content_versions
    WHERE owner_id=NEW.owner_id AND item_id=NEW.id;
  snapshot:=jsonb_build_object('capture',CASE WHEN TG_OP='INSERT' THEN 'saved_item_insert' ELSE 'saved_item_update' END,
    'provenance','unverified');
  IF NEW.content_type='text' THEN
    snapshot:=snapshot||jsonb_build_object('text',coalesce(nullif(NEW.extracted_text,''),NEW.indexed_text),
      'title',NEW.title,'source_url',NEW.source_url,'source_domain',NEW.source_domain,
      'source_section',NEW.source_section,'context',NEW.metadata);
  END IF;
  INSERT INTO public.content_versions(owner_id,item_id,version_no,provenance_status,
    source_url,provider,provider_version,content_type,mime_type,captured_at,capture_metadata)
  VALUES(NEW.owner_id,NEW.id,next_version,'legacy_unverified',NEW.source_url,
    NEW.metadata->>'provider',NEW.metadata->>'provider_version',NEW.content_type,
    NEW.metadata->>'mime_type',now(),snapshot);
  RETURN NEW;
END
$$;
REVOKE EXECUTE ON FUNCTION public.record_saved_item_content_version() FROM PUBLIC;

INSERT INTO public.schema_migrations(version) VALUES ('054_preserve_upload_version_contract');
COMMIT;
