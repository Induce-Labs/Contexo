BEGIN;

ALTER TABLE public.chunk_embeddings
  ADD COLUMN provider text NOT NULL DEFAULT 'openrouter',
  ADD COLUMN dimensions integer NOT NULL DEFAULT 1536 CHECK(dimensions BETWEEN 1 AND 2000);
DROP INDEX public.chunk_embeddings_cosine_idx;
ALTER TABLE public.chunk_embeddings
  ALTER COLUMN embedding TYPE public.vector USING embedding::public.vector,
  DROP CONSTRAINT chunk_embeddings_pkey,
  ADD PRIMARY KEY(owner_id,chunk_id,provider,model,dimensions,embedding_version),
  ADD CHECK(public.vector_dims(embedding)=dimensions);
CREATE INDEX chunk_embeddings_cosine_idx ON public.chunk_embeddings
  USING hnsw ((embedding::public.vector(1536)) public.vector_cosine_ops)
  WHERE provider='openrouter' AND model='openai/text-embedding-3-small'
    AND dimensions=1536 AND embedding_version='openrouter-v1';
CREATE INDEX chunk_embeddings_configuration_idx
  ON public.chunk_embeddings(owner_id,provider,model,dimensions,embedding_version,chunk_id);
CREATE INDEX content_chunks_owner_hash_idx ON public.content_chunks(owner_id,content_sha256)
  WHERE kind='child';
CREATE INDEX content_chunks_child_lexical_idx ON public.content_chunks
  USING gin (to_tsvector('simple',content)) WHERE kind='child';
CREATE INDEX space_extraction_result_scope_idx
  ON public.space_item_extraction_states(owner_id,space_id,extraction_id,item_id);

ALTER TABLE public.content_derivation_jobs
  ADD COLUMN embedding_provider text,
  ADD COLUMN embedding_model text,
  ADD COLUMN embedding_dimensions integer,
  ADD COLUMN embedding_version text;

CREATE FUNCTION public.reuse_chunk_embeddings(p_owner uuid,p_set uuid,p_provider text,p_model text,p_dimensions integer,p_version text)
RETURNS integer LANGUAGE sql SET search_path=pg_catalog,pg_temp AS $$
  WITH inserted AS (
    INSERT INTO public.chunk_embeddings(owner_id,chunk_id,provider,model,dimensions,embedding_version,embedding)
    SELECT c.owner_id,c.id,p_provider,p_model,p_dimensions,p_version,existing.embedding
    FROM public.content_chunks c
    JOIN LATERAL (
      SELECT e.embedding FROM public.content_chunks source
      JOIN public.chunk_embeddings e ON (e.owner_id,e.chunk_id)=(source.owner_id,source.id)
      WHERE source.owner_id=c.owner_id AND source.content_sha256=c.content_sha256
        AND source.kind='child' AND source.content=c.content
        AND (e.provider,e.model,e.dimensions,e.embedding_version)=(p_provider,p_model,p_dimensions,p_version)
      LIMIT 1
    ) existing ON true
    WHERE (c.owner_id,c.chunk_set_id)=(p_owner,p_set) AND c.kind='child'
      AND NOT EXISTS(SELECT FROM public.chunk_embeddings e
        WHERE (e.owner_id,e.chunk_id,e.provider,e.model,e.dimensions,e.embedding_version)=
          (c.owner_id,c.id,p_provider,p_model,p_dimensions,p_version))
    ON CONFLICT DO NOTHING RETURNING 1
  ) SELECT count(*)::integer FROM inserted
$$;
REVOKE ALL ON FUNCTION public.reuse_chunk_embeddings(uuid,uuid,text,text,integer,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.reuse_chunk_embeddings(uuid,uuid,text,text,integer,text)
  TO contexo_api,contexo_lease_owner;

-- Security invoker preserves the existing tenant RLS policies. Current
-- results and active, completed chunk sets are selected through membership.
CREATE FUNCTION public.space_indexed_children(p_owner uuid,p_space uuid)
RETURNS TABLE(chunk_id uuid,chunk_set_id uuid,item_id uuid)
LANGUAGE sql STABLE SET search_path=pg_catalog,pg_temp AS $$
  SELECT c.id,c.chunk_set_id,s.item_id
  FROM public.space_item_extraction_states s
  JOIN public.space_saved_items m ON (m.owner_id,m.space_id,m.item_id)=(s.owner_id,s.space_id,s.item_id)
  JOIN public.extraction_identities x ON (x.owner_id,x.id)=(s.owner_id,s.extraction_id)
  JOIN public.extraction_results r ON (r.owner_id,r.id)=(s.owner_id,coalesce(s.pinned_result_id,x.current_result_id))
  JOIN public.content_derivation_jobs j ON (j.owner_id,j.result_id)=(r.owner_id,r.id) AND j.status='completed'
  JOIN public.content_chunks c ON (c.owner_id,c.chunk_set_id)=(j.owner_id,j.chunk_set_id) AND c.kind='child'
  WHERE (s.owner_id,s.space_id)=(p_owner,p_space)
$$;
REVOKE ALL ON FUNCTION public.space_indexed_children(uuid,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.space_indexed_children(uuid,uuid) TO contexo_api;

CREATE FUNCTION public.space_lexical_index(p_owner uuid,p_space uuid,p_query text,p_limit integer)
RETURNS TABLE(chunk_id uuid,item_id uuid,score real)
LANGUAGE sql STABLE SET search_path=pg_catalog,pg_temp AS $$
  SELECT s.chunk_id,s.item_id,ts_rank_cd(to_tsvector('simple',c.content),websearch_to_tsquery('simple',p_query))
  FROM public.space_indexed_children(p_owner,p_space) s
  JOIN public.content_chunks c ON (c.owner_id,c.id)=(p_owner,s.chunk_id)
  WHERE c.kind='child' AND to_tsvector('simple',c.content) @@ websearch_to_tsquery('simple',p_query)
  ORDER BY 3 DESC,s.chunk_id LIMIT greatest(0,least(100,p_limit))
$$;
CREATE FUNCTION public.space_vector_index(p_owner uuid,p_space uuid,p_provider text,p_model text,
  p_dimensions integer,p_version text,p_vector public.vector,p_limit integer)
RETURNS TABLE(chunk_id uuid,item_id uuid,distance double precision)
LANGUAGE plpgsql STABLE SET search_path=pg_catalog,pg_temp AS $$
BEGIN
  IF public.vector_dims(p_vector) IS DISTINCT FROM p_dimensions THEN
    RAISE EXCEPTION 'Query vector dimension mismatch' USING ERRCODE='22023';
  END IF;
  RETURN QUERY WITH compatible AS MATERIALIZED (
    SELECT s.chunk_id,s.item_id,e.embedding
    FROM public.space_indexed_children(p_owner,p_space) s
    JOIN public.chunk_embeddings e ON (e.owner_id,e.chunk_id)=(p_owner,s.chunk_id)
    WHERE (e.provider,e.model,e.dimensions,e.embedding_version)=(p_provider,p_model,p_dimensions,p_version)
  )
  SELECT m.chunk_id,m.item_id,m.embedding OPERATOR(public.<=>) p_vector
  FROM compatible m ORDER BY 3,m.chunk_id LIMIT greatest(0,least(100,p_limit));
END
$$;
REVOKE ALL ON FUNCTION public.space_lexical_index(uuid,uuid,text,integer),
  public.space_vector_index(uuid,uuid,text,text,integer,text,public.vector,integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.space_lexical_index(uuid,uuid,text,integer),
  public.space_vector_index(uuid,uuid,text,text,integer,text,public.vector,integer) TO contexo_api;

SET LOCAL ROLE contexo_lease_owner;
CREATE FUNCTION extraction_lease.bind_embedding_configuration(p_job uuid,p_generation bigint,p_capability bytea,
  p_provider text,p_model text,p_dimensions integer,p_version text)
RETURNS TABLE(provider text,model text,dimensions integer,version text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.content_derivation_jobs;
BEGIN
  j:=extraction_lease.lock_derivation(p_job,p_generation,p_capability);
  IF j.embedding_provider IS NULL OR j.stage='chunking' THEN
    IF p_provider IS NULL OR p_provider NOT IN ('openrouter','openai') OR p_model IS NULL
       OR length(p_model) NOT BETWEEN 1 AND 200 OR p_version IS NULL OR length(p_version) NOT BETWEEN 1 AND 100
       OR p_dimensions IS NULL OR p_dimensions NOT BETWEEN 1 AND 2000 THEN
      RAISE EXCEPTION 'Invalid embedding configuration' USING ERRCODE='22023';
    END IF;
    UPDATE public.content_derivation_jobs d SET embedding_provider=p_provider,embedding_model=p_model,
      embedding_dimensions=p_dimensions,embedding_version=p_version WHERE d.id=j.id RETURNING d.* INTO j;
  END IF;
  RETURN QUERY SELECT j.embedding_provider,j.embedding_model,j.embedding_dimensions,j.embedding_version;
END
$$;

CREATE FUNCTION extraction_lease.retry_embedding_job(p_job uuid,p_generation bigint,p_capability bytea,p_delay integer)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.content_derivation_jobs;
BEGIN
  j:=extraction_lease.lock_derivation(p_job,p_generation,p_capability);
  UPDATE public.content_derivation_jobs SET status=CASE WHEN attempts<5 THEN 'pending' ELSE 'dead' END,
    processor_login=NULL,capability_digest=NULL,lease_expires_at=NULL,last_error='embedding_rate_limited',
    available_at=clock_timestamp()+make_interval(secs=>least(3600,greatest(p_delay,30*power(2,attempts)::int))),
    updated_at=clock_timestamp() WHERE id=j.id;
END
$$;

REVOKE ALL ON FUNCTION extraction_lease.bind_embedding_configuration(uuid,bigint,bytea,text,text,integer,text),
  extraction_lease.retry_embedding_job(uuid,bigint,bytea,integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION extraction_lease.bind_embedding_configuration(uuid,bigint,bytea,text,text,integer,text),
  extraction_lease.retry_embedding_job(uuid,bigint,bytea,integer) TO contexo_derivation_scope;
CREATE OR REPLACE FUNCTION extraction_lease.derivation_batch(p_job uuid,p_generation bigint,p_capability bytea)
RETURNS TABLE(chunk_id uuid,content text) LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.content_derivation_jobs;
BEGIN
  j:=extraction_lease.lock_derivation(p_job,p_generation,p_capability);
  j.embedding_provider:=coalesce(j.embedding_provider,'openrouter');
  j.embedding_model:=coalesce(j.embedding_model,'openai/text-embedding-3-small');
  j.embedding_dimensions:=coalesce(j.embedding_dimensions,1536);
  j.embedding_version:=coalesce(j.embedding_version,'openrouter-v1');
  IF j.chunk_set_id IS NULL THEN RAISE EXCEPTION 'Chunks not prepared' USING ERRCODE='22023'; END IF;
  UPDATE public.content_derivation_jobs SET lease_expires_at=clock_timestamp()+interval '2 minutes',updated_at=clock_timestamp() WHERE id=j.id;
  PERFORM public.reuse_chunk_embeddings(j.owner_id,j.chunk_set_id,j.embedding_provider,j.embedding_model,j.embedding_dimensions,j.embedding_version);
  RETURN QUERY SELECT c.id,c.content FROM public.content_chunks c
    WHERE (c.owner_id,c.chunk_set_id)=(j.owner_id,j.chunk_set_id) AND c.kind='child' AND NOT EXISTS
      (SELECT FROM public.chunk_embeddings e WHERE (e.owner_id,e.chunk_id)=(c.owner_id,c.id)
        AND (e.provider,e.model,e.dimensions,e.embedding_version)=(j.embedding_provider,j.embedding_model,j.embedding_dimensions,j.embedding_version))
    ORDER BY c.ordinal LIMIT 16;
END
$$;

CREATE OR REPLACE FUNCTION extraction_lease.store_derivation_embeddings(p_job uuid,p_generation bigint,p_capability bytea,p_vectors jsonb)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.content_derivation_jobs; v record;
BEGIN
  j:=extraction_lease.lock_derivation(p_job,p_generation,p_capability);
  j.embedding_provider:=coalesce(j.embedding_provider,'openrouter');
  j.embedding_model:=coalesce(j.embedding_model,'openai/text-embedding-3-small');
  j.embedding_dimensions:=coalesce(j.embedding_dimensions,1536);
  j.embedding_version:=coalesce(j.embedding_version,'openrouter-v1');
  IF jsonb_typeof(p_vectors) IS DISTINCT FROM 'array' OR jsonb_array_length(p_vectors) NOT BETWEEN 1 AND 16 THEN
    RAISE EXCEPTION 'Invalid vector batch' USING ERRCODE='22023';
  END IF;
  FOR v IN SELECT * FROM jsonb_to_recordset(p_vectors) AS x(chunk_id uuid,embedding jsonb) LOOP
    IF NOT EXISTS (SELECT FROM public.content_chunks c
        WHERE (c.owner_id,c.chunk_set_id,c.id)=(j.owner_id,j.chunk_set_id,v.chunk_id) AND c.kind='child')
      OR jsonb_typeof(v.embedding) IS DISTINCT FROM 'array' OR jsonb_array_length(v.embedding)<>j.embedding_dimensions THEN
      RAISE EXCEPTION 'Invalid chunk or embedding dimension' USING ERRCODE='22023';
    END IF;
    INSERT INTO public.chunk_embeddings(owner_id,chunk_id,provider,model,dimensions,embedding_version,embedding)
      VALUES(j.owner_id,v.chunk_id,j.embedding_provider,j.embedding_model,j.embedding_dimensions,j.embedding_version,v.embedding::text::public.vector)
      ON CONFLICT DO NOTHING;
  END LOOP;
END
$$;

CREATE OR REPLACE FUNCTION extraction_lease.finish_derivation(p_job uuid,p_generation bigint,p_capability bytea)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.content_derivation_jobs;
BEGIN
  j:=extraction_lease.lock_derivation(p_job,p_generation,p_capability);
  j.embedding_provider:=coalesce(j.embedding_provider,'openrouter');
  j.embedding_model:=coalesce(j.embedding_model,'openai/text-embedding-3-small');
  j.embedding_dimensions:=coalesce(j.embedding_dimensions,1536);
  j.embedding_version:=coalesce(j.embedding_version,'openrouter-v1');
  IF j.chunk_set_id IS NULL OR EXISTS(SELECT FROM public.content_chunks c
    WHERE (c.owner_id,c.chunk_set_id)=(j.owner_id,j.chunk_set_id) AND c.kind='child' AND NOT EXISTS(
      SELECT FROM public.chunk_embeddings e WHERE (e.owner_id,e.chunk_id)=(c.owner_id,c.id)
      AND (e.provider,e.model,e.dimensions,e.embedding_version)=(j.embedding_provider,j.embedding_model,j.embedding_dimensions,j.embedding_version))) THEN
    RAISE EXCEPTION 'Derivation incomplete' USING ERRCODE='22023';
  END IF;
  UPDATE public.content_derivation_jobs SET status='completed',stage='indexed',processor_login=NULL,
    capability_digest=NULL,lease_expires_at=NULL,last_error=NULL,updated_at=clock_timestamp() WHERE id=j.id;
END
$$;

RESET ROLE;
INSERT INTO public.schema_migrations(version) VALUES ('060_embedding_configurations');
COMMIT;

