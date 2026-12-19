BEGIN;

ALTER TABLE public.extraction_identities DROP CONSTRAINT item_extractions_extraction_type_check;
ALTER TABLE public.extraction_identities ADD CONSTRAINT item_extractions_extraction_type_check
  CHECK(extraction_type IN ('webpage','social_profile','social_post','document','image','text'));

CREATE OR REPLACE FUNCTION public.record_saved_item_content_version() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE next_version integer; snapshot jsonb;
BEGIN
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
  snapshot:=jsonb_build_object('capture','saved_item_write','version_source','database_trigger');
  IF NEW.content_type='text' THEN
    snapshot:=snapshot||jsonb_build_object('text',coalesce(nullif(NEW.extracted_text,''),NEW.indexed_text),
      'title',NEW.title,'source_url',NEW.source_url,'source_domain',NEW.source_domain,
      'source_section',NEW.source_section,'context',NEW.metadata);
  END IF;
  INSERT INTO public.content_versions(owner_id,item_id,version_no,provenance_status,
    source_url,provider,content_type,captured_at,capture_metadata)
  VALUES(NEW.owner_id,NEW.id,next_version,'legacy_unverified',NEW.source_url,
    NEW.metadata->>'provider',NEW.content_type,now(),snapshot);
  RETURN NEW;
END
$$;
REVOKE EXECUTE ON FUNCTION public.record_saved_item_content_version() FROM PUBLIC;
DROP TRIGGER saved_items_content_version_update ON public.saved_items;
CREATE TRIGGER saved_items_content_version_update AFTER UPDATE OF source_url,content_type,extracted_text,indexed_text,metadata,title,source_section,source_domain
  ON public.saved_items FOR EACH ROW EXECUTE FUNCTION public.record_saved_item_content_version();

-- Existing snippets receive a new snapshot of the current captured text.
-- Historical content versions and previously committed results are retained.
INSERT INTO public.content_versions(owner_id,item_id,version_no,provenance_status,source_url,provider,content_type,capture_metadata)
SELECT i.owner_id,i.id,coalesce(v.version_no,0)+1,'legacy_unverified',i.source_url,i.metadata->>'provider',i.content_type,
  jsonb_build_object('capture','saved_text_migration','text',coalesce(nullif(i.extracted_text,''),i.indexed_text),
    'title',i.title,'source_url',i.source_url,'source_domain',i.source_domain,'source_section',i.source_section,'context',i.metadata)
FROM public.saved_items i LEFT JOIN LATERAL
 (SELECT version_no FROM public.content_versions x WHERE (x.owner_id,x.item_id)=(i.owner_id,i.id) ORDER BY version_no DESC LIMIT 1) v ON true
WHERE i.content_type='text' AND coalesce(nullif(i.extracted_text,''),i.indexed_text,'')<>'';

GRANT SELECT (owner_id,item_id,content_version_id,metadata) ON public.uploaded_assets TO contexo_lease_owner;
CREATE POLICY scoped_document_metadata ON public.uploaded_assets FOR SELECT TO contexo_lease_owner USING(true);
SET LOCAL ROLE contexo_lease_owner;
CREATE FUNCTION extraction_lease.get_saved_text(p_job uuid,p_generation bigint,p_capability bytea)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.extraction_jobs; result jsonb;
BEGIN
  j:=extraction_lease.lock_assignment(p_job,p_generation,p_capability);
  SELECT v.capture_metadata INTO result FROM public.content_versions v
  JOIN public.extraction_identities e ON (e.owner_id,e.id)=(j.owner_id,j.extraction_id)
  WHERE (v.owner_id,v.item_id,v.id)=(j.owner_id,j.item_id,j.content_version_id)
    AND v.content_type='text' AND e.extraction_type='text';
  IF NOT FOUND THEN RAISE EXCEPTION 'Invalid text input binding' USING ERRCODE='42501'; END IF;
  RETURN result;
END
$$;
REVOKE EXECUTE ON FUNCTION extraction_lease.get_saved_text(uuid,bigint,bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION extraction_lease.get_saved_text(uuid,bigint,bytea) TO contexo_processor_scope;

CREATE FUNCTION extraction_lease.get_document_name(p_job uuid,p_generation bigint,p_capability bytea)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.extraction_jobs; original_name text;
BEGIN
  j:=extraction_lease.lock_assignment(p_job,p_generation,p_capability);
  SELECT a.metadata->>'original_filename' INTO original_name FROM public.uploaded_assets a
    WHERE (a.owner_id,a.item_id,a.content_version_id)=(j.owner_id,j.item_id,j.content_version_id)
    LIMIT 1;
  RETURN original_name;
END
$$;
REVOKE EXECUTE ON FUNCTION extraction_lease.get_document_name(uuid,bigint,bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION extraction_lease.get_document_name(uuid,bigint,bytea) TO contexo_processor_scope;
RESET ROLE;
INSERT INTO public.schema_migrations(version) VALUES ('053_saved_text_extraction');
COMMIT;
