BEGIN;
SET LOCAL ROLE contexo_lease_owner;

-- Keep the queue read limit and vector write limit in sync.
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
    ORDER BY c.ordinal LIMIT 32;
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
  IF jsonb_typeof(p_vectors) IS DISTINCT FROM 'array' OR jsonb_array_length(p_vectors) NOT BETWEEN 1 AND 32 THEN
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

RESET ROLE;
INSERT INTO public.schema_migrations(version) VALUES ('069_derivation_embedding_batch_32');
COMMIT;
