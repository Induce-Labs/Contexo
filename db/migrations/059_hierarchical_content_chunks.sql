BEGIN;

ALTER TABLE public.content_chunks
  ADD COLUMN kind text NOT NULL DEFAULT 'child' CHECK(kind IN ('child','parent')),
  ADD COLUMN parent_chunk_id uuid,
  ADD COLUMN token_count integer CHECK(token_count>0),
  ADD COLUMN source_locator jsonb NOT NULL DEFAULT '{}' CHECK(jsonb_typeof(source_locator)='object'),
  ADD CONSTRAINT content_chunk_set_identity UNIQUE(owner_id,chunk_set_id,id),
  ADD CONSTRAINT content_chunk_parent_fk FOREIGN KEY(owner_id,chunk_set_id,parent_chunk_id)
    REFERENCES public.content_chunks(owner_id,chunk_set_id,id),
  ADD CHECK(kind='child' OR parent_chunk_id IS NULL);

GRANT EXECUTE ON FUNCTION public.app_current_owner_id() TO contexo_lease_owner;
SET LOCAL ROLE contexo_lease_owner;
CREATE FUNCTION extraction_lease.hierarchical_derivation_input(p_job uuid,p_generation bigint,p_capability bytea)
RETURNS TABLE(stage text,source_text text,document jsonb)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.content_derivation_jobs;
BEGIN
  j:=extraction_lease.lock_derivation(p_job,p_generation,p_capability);
  RETURN QUERY SELECT j.stage,
    CASE WHEN j.chunk_set_id IS NULL THEN coalesce(nullif(r.extracted_text,''),r.data#>>'{data,markdown}',r.data->>'markdown') END,
    CASE WHEN j.chunk_set_id IS NULL THEN coalesce(r.normalized_content,
      jsonb_build_object('source',jsonb_build_object('type',e.extraction_type,'metadata',
        coalesce((r.data->'normalized_social')-'posts'::text,'{}'::jsonb)),
        'blocks',CASE WHEN jsonb_typeof(r.data->'content')='array' THEN (
          SELECT jsonb_agg(jsonb_build_object('ordinal',n,'kind',coalesce(b->>'type','paragraph'),
            'origin',coalesce(b->>'origin','extracted'),'text',b->>'text','structure',b-'text'::text) ORDER BY n)
          FROM jsonb_array_elements(r.data->'content') WITH ORDINALITY AS x(b,n))
        WHEN jsonb_typeof(r.data#>'{normalized_social,posts}')='array' THEN (
          SELECT jsonb_agg(jsonb_build_object('ordinal',n,'kind','post','origin','extracted','text',b->>'text',
            'structure',b-'text'::text-'transcript'::text,
            'transcript',jsonb_build_object('value',b->'transcript')) ORDER BY n)
          FROM jsonb_array_elements(r.data#>'{normalized_social,posts}') WITH ORDINALITY AS x(b,n))
        END)) END
  FROM public.extraction_results r JOIN public.extraction_identities e
    ON (e.owner_id,e.id)=(r.owner_id,r.extraction_id)
  WHERE (r.owner_id,r.id)=(j.owner_id,j.result_id);
END
$$;

CREATE FUNCTION extraction_lease.store_hierarchical_chunks(
  p_job uuid,p_generation bigint,p_capability bytea,p_version text,p_chunks jsonb)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.content_derivation_jobs; set_id uuid; c record; parent_id uuid;
  expected_ordinal integer:=0; chunk_id uuid;
BEGIN
  j:=extraction_lease.lock_derivation(p_job,p_generation,p_capability);
  IF j.chunk_set_id IS NOT NULL THEN RETURN j.chunk_set_id; END IF;
  IF p_version IS NULL OR p_version !~ '^hierarchical-v1:cl100k_base:[0-9]{3,4}:[0-9]{3,4}:[0-9]{1,4}$'
     OR jsonb_typeof(p_chunks) IS DISTINCT FROM 'array' THEN
    RAISE EXCEPTION 'Invalid hierarchy payload' USING ERRCODE='22023';
  END IF;
  IF jsonb_array_length(p_chunks)=0 THEN
    IF EXISTS(SELECT FROM public.extraction_results r WHERE (r.owner_id,r.id)=(j.owner_id,j.result_id)
      AND coalesce(nullif(r.extracted_text,''),r.data#>>'{data,markdown}',r.data->>'markdown','') ~ '[^[:space:]]') THEN
      RAISE EXCEPTION 'Readable result requires chunks' USING ERRCODE='22023';
    END IF;
    UPDATE public.content_derivation_jobs SET status='skipped',processor_login=NULL,capability_digest=NULL,
      lease_expires_at=NULL,last_error='no_text',updated_at=clock_timestamp() WHERE id=j.id;
    RETURN NULL;
  END IF;
  PERFORM pg_advisory_xact_lock(hashtextextended(j.result_id::text||':'||p_version,1));
  SELECT id INTO set_id FROM public.content_chunk_sets
    WHERE owner_id=j.owner_id AND result_id=j.result_id AND chunk_version=p_version;
  IF NOT FOUND THEN
    INSERT INTO public.content_chunk_sets(owner_id,extraction_id,result_id,chunk_version)
      VALUES(j.owner_id,j.extraction_id,j.result_id,p_version) RETURNING id INTO set_id;
    FOR c IN SELECT * FROM jsonb_to_recordset(p_chunks) AS x(ordinal integer,kind text,text text,
        parent_ordinal integer,start_offset integer,end_offset integer,token_count integer,locator jsonb)
      ORDER BY ordinal LOOP
      IF c.ordinal IS DISTINCT FROM expected_ordinal OR c.kind IS NULL OR c.kind NOT IN ('parent','child')
          OR c.text IS NULL OR c.text !~ '[^[:space:]]' OR octet_length(c.text)>64000
          OR c.token_count IS NULL OR c.token_count NOT BETWEEN 1 AND 2000
          OR jsonb_typeof(c.locator) IS DISTINCT FROM 'object' THEN
        RAISE EXCEPTION 'Invalid hierarchy chunk' USING ERRCODE='22023';
      END IF;
      parent_id:=NULL;
      IF c.parent_ordinal IS NOT NULL THEN
        SELECT p.id INTO parent_id FROM public.content_chunks p
          WHERE p.owner_id=j.owner_id AND p.chunk_set_id=set_id AND p.ordinal=c.parent_ordinal AND p.kind='parent'
          AND substring(p.content FROM c.start_offset+1 FOR length(c.text))=c.text;
        IF parent_id IS NULL OR c.kind<>'child' THEN
          RAISE EXCEPTION 'Invalid parent chunk reference' USING ERRCODE='22023';
        END IF;
      END IF;
      chunk_id:=md5(j.result_id::text||':'||p_version||':'||c.ordinal::text)::uuid;
      INSERT INTO public.content_chunks(id,owner_id,chunk_set_id,ordinal,kind,parent_chunk_id,
          start_offset,end_offset,content,content_sha256,token_count,source_locator)
        VALUES(chunk_id,j.owner_id,set_id,c.ordinal,c.kind,parent_id,coalesce(c.start_offset,0),
          coalesce(c.end_offset,length(c.text)),c.text,encode(sha256(convert_to(c.text,'UTF8')),'hex'),
          c.token_count,c.locator);
      expected_ordinal:=expected_ordinal+1;
    END LOOP;
    IF NOT EXISTS(SELECT FROM public.content_chunks WHERE owner_id=j.owner_id AND chunk_set_id=set_id AND kind='child') THEN
      RAISE EXCEPTION 'Hierarchy requires children' USING ERRCODE='22023';
    END IF;
  END IF;
  UPDATE public.content_derivation_jobs SET chunk_set_id=set_id,stage='embedding',updated_at=clock_timestamp() WHERE id=j.id;
  RETURN set_id;
END
$$;
REVOKE ALL ON FUNCTION extraction_lease.hierarchical_derivation_input(uuid,bigint,bytea),
  extraction_lease.store_hierarchical_chunks(uuid,bigint,bytea,text,jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION extraction_lease.hierarchical_derivation_input(uuid,bigint,bytea),
  extraction_lease.store_hierarchical_chunks(uuid,bigint,bytea,text,jsonb) TO contexo_derivation_scope;

-- Keep the existing batch and completion protocol for jobs checkpointed
-- before this migration. Only retrieval children need vectors.
CREATE OR REPLACE FUNCTION extraction_lease.derivation_batch(p_job uuid,p_generation bigint,p_capability bytea)
RETURNS TABLE(chunk_id uuid,content text) LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.content_derivation_jobs;
BEGIN
  j:=extraction_lease.lock_derivation(p_job,p_generation,p_capability);
  IF j.chunk_set_id IS NULL THEN RAISE EXCEPTION 'Chunks not prepared' USING ERRCODE='22023'; END IF;
  UPDATE public.content_derivation_jobs SET lease_expires_at=clock_timestamp()+interval '2 minutes',updated_at=clock_timestamp() WHERE id=j.id;
  RETURN QUERY SELECT c.id,c.content FROM public.content_chunks c
    WHERE (c.owner_id,c.chunk_set_id)=(j.owner_id,j.chunk_set_id) AND c.kind='child' AND NOT EXISTS
      (SELECT FROM public.chunk_embeddings e WHERE (e.owner_id,e.chunk_id)=(c.owner_id,c.id)
        AND e.model='openai/text-embedding-3-small' AND e.embedding_version='openrouter-v1')
    ORDER BY c.ordinal LIMIT 16;
END
$$;

CREATE OR REPLACE FUNCTION extraction_lease.store_derivation_embeddings(p_job uuid,p_generation bigint,p_capability bytea,p_vectors jsonb)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.content_derivation_jobs; v record;
BEGIN
  j:=extraction_lease.lock_derivation(p_job,p_generation,p_capability);
  IF jsonb_typeof(p_vectors) IS DISTINCT FROM 'array' OR jsonb_array_length(p_vectors) NOT BETWEEN 1 AND 16 THEN
    RAISE EXCEPTION 'Invalid vector batch' USING ERRCODE='22023';
  END IF;
  FOR v IN SELECT * FROM jsonb_to_recordset(p_vectors) AS x(chunk_id uuid,embedding jsonb) LOOP
    IF NOT EXISTS (SELECT FROM public.content_chunks c
        WHERE (c.owner_id,c.chunk_set_id,c.id)=(j.owner_id,j.chunk_set_id,v.chunk_id) AND c.kind='child')
      OR jsonb_typeof(v.embedding) IS DISTINCT FROM 'array' OR jsonb_array_length(v.embedding)<>1536 THEN
      RAISE EXCEPTION 'Invalid chunk or embedding dimension' USING ERRCODE='22023';
    END IF;
    INSERT INTO public.chunk_embeddings(owner_id,chunk_id,model,embedding_version,embedding)
      VALUES(j.owner_id,v.chunk_id,'openai/text-embedding-3-small','openrouter-v1',v.embedding::text::public.vector)
      ON CONFLICT DO NOTHING;
  END LOOP;
END
$$;

CREATE OR REPLACE FUNCTION extraction_lease.finish_derivation(p_job uuid,p_generation bigint,p_capability bytea)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.content_derivation_jobs;
BEGIN
  j:=extraction_lease.lock_derivation(p_job,p_generation,p_capability);
  IF j.chunk_set_id IS NULL OR EXISTS(SELECT FROM public.content_chunks c
    WHERE (c.owner_id,c.chunk_set_id)=(j.owner_id,j.chunk_set_id) AND c.kind='child' AND NOT EXISTS(
      SELECT FROM public.chunk_embeddings e WHERE (e.owner_id,e.chunk_id)=(c.owner_id,c.id)
      AND e.model='openai/text-embedding-3-small' AND e.embedding_version='openrouter-v1')) THEN
    RAISE EXCEPTION 'Derivation incomplete' USING ERRCODE='22023';
  END IF;
  UPDATE public.content_derivation_jobs SET status='completed',stage='indexed',processor_login=NULL,
    capability_digest=NULL,lease_expires_at=NULL,last_error=NULL,updated_at=clock_timestamp() WHERE id=j.id;
END
$$;

CREATE FUNCTION extraction_lease.requeue_hierarchical_derivation(p_result uuid)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
  INSERT INTO public.content_derivation_jobs(owner_id,extraction_id,result_id,item_id)
  SELECT r.owner_id,r.extraction_id,r.id,r.item_id
  FROM public.extraction_results r WHERE r.id=p_result AND r.owner_id=public.app_current_owner_id()
    AND EXISTS(SELECT FROM public.space_saved_items m WHERE (m.owner_id,m.item_id)=(r.owner_id,r.item_id))
  ON CONFLICT(owner_id,result_id) DO UPDATE SET status='pending',stage='chunking',chunk_set_id=NULL,
    attempts=0,last_error=NULL,available_at=clock_timestamp(),updated_at=clock_timestamp()
    WHERE content_derivation_jobs.status IN ('completed','skipped','cancelled','dead');
  RETURN FOUND;
END
$$;
REVOKE ALL ON FUNCTION extraction_lease.requeue_hierarchical_derivation(uuid) FROM PUBLIC;
RESET ROLE;
GRANT USAGE ON SCHEMA extraction_lease TO contexo_api;
GRANT EXECUTE ON FUNCTION extraction_lease.requeue_hierarchical_derivation(uuid) TO contexo_api;
INSERT INTO public.schema_migrations(version) VALUES ('059_hierarchical_content_chunks');
COMMIT;


