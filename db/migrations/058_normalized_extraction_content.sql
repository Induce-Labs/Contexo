BEGIN;
ALTER TABLE public.extraction_results ADD COLUMN normalized_content jsonb;

CREATE FUNCTION public.attach_normalized_extraction_content()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
  source_record record;
  payload jsonb := NEW.data;
  blocks jsonb;
  text_content text;
BEGIN
  SELECT e.extraction_type,e.recipe_key,e.recipe_manifest,
         coalesce(v.source_url,e.source_url) AS original_url,
         v.input_manifest_id,v.provenance_status AS input_provenance,
         m.fingerprint_algorithm,m.input_fingerprint,i.title,
         coalesce(a.finished_at,NEW.created_at) AS completed_at,pe.provider
    INTO STRICT source_record
    FROM public.extraction_identities e
    JOIN public.content_versions v ON (v.owner_id,v.item_id,v.id)=(NEW.owner_id,NEW.item_id,NEW.content_version_id)
    JOIN public.saved_items i ON (i.owner_id,i.id)=(v.owner_id,v.item_id)
    LEFT JOIN public.input_manifests m ON (m.owner_id,m.id)=(v.owner_id,v.input_manifest_id)
    LEFT JOIN public.extraction_job_attempts a ON (a.owner_id,a.id)=(NEW.owner_id,NEW.attempt_id)
    LEFT JOIN public.provider_execution_evidence pe ON (pe.owner_id,pe.id)=(NEW.owner_id,NEW.provider_evidence_id)
    WHERE (e.owner_id,e.id)=(NEW.owner_id,NEW.extraction_id);

  text_content := coalesce(nullif(NEW.extracted_text,''),payload#>>'{data,markdown}',payload->>'markdown');
  IF source_record.extraction_type IN ('document','image') AND jsonb_typeof(payload->'content')='array' THEN
    SELECT coalesce(jsonb_agg(jsonb_build_object('ordinal',n,'kind',coalesce(b->>'type','paragraph'),
      'origin',CASE WHEN b->>'origin'='ocr' THEN 'ocr' ELSE 'extracted' END,
      'text',b->>'text','structure',b-'text'-'origin'-'type') ORDER BY n),'[]'::jsonb)
      INTO blocks FROM jsonb_array_elements(payload->'content') WITH ORDINALITY AS x(b,n);
  ELSIF jsonb_typeof(payload#>'{normalized_social,posts}')='array' THEN
    SELECT coalesce(jsonb_agg(jsonb_build_object('ordinal',n,'kind','post','origin','extracted','text',b->>'text',
      'structure',b-'text'-'transcript',
      'transcript',CASE WHEN b->'transcript'<>'null'::jsonb THEN
        jsonb_build_object('origin','transcribed','value',b->'transcript') END) ORDER BY n),'[]'::jsonb)
      INTO blocks FROM jsonb_array_elements(payload#>'{normalized_social,posts}') WITH ORDINALITY AS x(b,n);
  ELSIF text_content IS NOT NULL THEN
    blocks := jsonb_build_array(jsonb_build_object('ordinal',1,
      'kind',CASE WHEN source_record.extraction_type='webpage' THEN 'markdown' ELSE 'text' END,
      'origin',CASE WHEN source_record.extraction_type='text' THEN 'captured' ELSE 'extracted' END,
      'text',text_content));
  END IF;

  NEW.normalized_content := jsonb_build_object(
    'version',1,'owner_id',NEW.owner_id,'item_id',NEW.item_id,'content_version_id',NEW.content_version_id,
    'result_id',NEW.id,'input_binding_id',NEW.input_binding_id,
    'source',jsonb_build_object('type',source_record.extraction_type,'original_url',source_record.original_url,
      'title',coalesce(payload#>>'{source,title}',payload#>>'{document,title}',source_record.title),
      'file_manifest_id',source_record.input_manifest_id,'filename',coalesce(NEW.filename,payload#>>'{document,filename}'),
      'metadata',coalesce(payload->'source',payload#>'{document,metadata}',
        (payload->'normalized_social')-'posts'::text,'{}'::jsonb)),
    'provenance',jsonb_build_object('result_status',NEW.provenance_status,'input_status',source_record.input_provenance,
      'provider',coalesce(source_record.provider,source_record.recipe_manifest->>'provider'),
      'method',source_record.recipe_manifest->>'method','recipe_version',source_record.recipe_manifest->>'recipe_version',
      'recipe_key',source_record.recipe_key,'fingerprint_algorithm',source_record.fingerprint_algorithm,
      'input_fingerprint',source_record.input_fingerprint,'completed_at',source_record.completed_at,
      'provider_evidence_id',NEW.provider_evidence_id),
    'blocks',coalesce(blocks,'[]'::jsonb));
  RETURN NEW;
END
$$;
REVOKE ALL ON FUNCTION public.attach_normalized_extraction_content() FROM PUBLIC;

CREATE TRIGGER attach_normalized_extraction_content BEFORE INSERT ON public.extraction_results
  FOR EACH ROW EXECUTE FUNCTION public.attach_normalized_extraction_content();

INSERT INTO public.schema_migrations(version) VALUES ('058_normalized_extraction_content');
COMMIT;
