BEGIN;

CREATE OR REPLACE FUNCTION record_saved_item_content_version() RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path=pg_catalog,public
AS $$
DECLARE next_version INTEGER;
BEGIN
    -- Uploads create a verified version after receiving the exact bytes.
    -- Avoid creating an intermediate, unverifiable version for that path.
    IF TG_OP='INSERT' AND current_setting('app.skip_initial_content_version',true)='true' THEN
        RETURN NEW;
    END IF;

    IF TG_OP='UPDATE' AND
       NEW.source_url IS NOT DISTINCT FROM OLD.source_url AND
       NEW.content_type IS NOT DISTINCT FROM OLD.content_type AND
       NEW.extracted_text IS NOT DISTINCT FROM OLD.extracted_text AND
       NEW.indexed_text IS NOT DISTINCT FROM OLD.indexed_text AND
       NEW.metadata IS NOT DISTINCT FROM OLD.metadata THEN
        RETURN NEW;
    END IF;
    SELECT COALESCE(max(version_no),0)+1 INTO next_version
    FROM public.content_versions WHERE owner_id=NEW.owner_id AND item_id=NEW.id;
    INSERT INTO public.content_versions(owner_id,item_id,version_no,provenance_status,
                source_url,provider,provider_version,content_type,mime_type,captured_at,capture_metadata)
    VALUES(NEW.owner_id,NEW.id,next_version,'legacy_unverified',NEW.source_url,
           NEW.metadata->>'provider',NEW.metadata->>'provider_version',NEW.content_type,
           NEW.metadata->>'mime_type',now(),
           jsonb_build_object('capture',CASE WHEN TG_OP='INSERT' THEN 'saved_item_insert' ELSE 'saved_item_update' END,
                              'provenance','unverified'));
    RETURN NEW;
END;
$$;

INSERT INTO schema_migrations(version) VALUES ('037_initial_content_versions')
ON CONFLICT(version) DO NOTHING;
COMMIT;
