BEGIN;

CREATE INDEX content_chunks_lexical_idx ON public.content_chunks
  USING gin (to_tsvector('simple',content));
CREATE INDEX chunk_embeddings_cosine_idx ON public.chunk_embeddings
  USING hnsw (embedding vector_cosine_ops);
CREATE INDEX chunk_embeddings_model_idx ON public.chunk_embeddings(owner_id,model,embedding_version);

CREATE ROLE contexo_derivation_scope NOLOGIN;
GRANT USAGE ON SCHEMA extraction_lease TO contexo_derivation_scope;

CREATE TABLE public.content_derivation_jobs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id uuid NOT NULL,
  extraction_id uuid NOT NULL,
  result_id uuid NOT NULL,
  item_id uuid NOT NULL,
  chunk_set_id uuid,
  status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','running','completed','skipped','cancelled','dead')),
  stage text NOT NULL DEFAULT 'chunking' CHECK(stage IN ('chunking','embedding','indexed')),
  attempts integer NOT NULL DEFAULT 0,
  generation bigint NOT NULL DEFAULT 0,
  processor_login name,
  capability_digest bytea,
  lease_expires_at timestamptz,
  available_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  last_error text,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE(owner_id,result_id),
  FOREIGN KEY(owner_id,extraction_id,result_id) REFERENCES public.extraction_results(owner_id,extraction_id,id),
  FOREIGN KEY(owner_id,chunk_set_id) REFERENCES public.content_chunk_sets(owner_id,id),
  CHECK ((status='running' AND processor_login IS NOT NULL AND capability_digest IS NOT NULL
       AND octet_length(capability_digest)=32 AND lease_expires_at IS NOT NULL)
     OR (status<>'running' AND processor_login IS NULL AND capability_digest IS NULL AND lease_expires_at IS NULL))
);
CREATE INDEX derivation_jobs_ready_idx ON public.content_derivation_jobs(status,available_at,created_at);
ALTER TABLE public.content_derivation_jobs ENABLE ROW LEVEL SECURITY;
CREATE POLICY derivation_owner_read ON public.content_derivation_jobs FOR SELECT TO contexo_api
  USING(owner_id=public.app_current_owner_id());
CREATE POLICY derivation_lease_access ON public.content_derivation_jobs TO contexo_lease_owner USING(true) WITH CHECK(true);
GRANT SELECT ON public.content_derivation_jobs TO contexo_api;
GRANT SELECT,INSERT,UPDATE ON public.content_derivation_jobs TO contexo_lease_owner;
GRANT SELECT,INSERT ON public.content_chunk_sets,public.content_chunks,public.chunk_embeddings TO contexo_lease_owner;
CREATE POLICY derivation_lease_access ON public.content_chunk_sets TO contexo_lease_owner USING(true) WITH CHECK(true);
CREATE POLICY derivation_lease_access ON public.content_chunks TO contexo_lease_owner USING(true) WITH CHECK(true);
CREATE POLICY derivation_lease_access ON public.chunk_embeddings TO contexo_lease_owner USING(true) WITH CHECK(true);

SET LOCAL ROLE contexo_lease_owner;

CREATE FUNCTION extraction_lease.queue_derivation(p_result uuid)
RETURNS void LANGUAGE sql SET search_path=pg_catalog,pg_temp AS $$
  INSERT INTO public.content_derivation_jobs(owner_id,extraction_id,result_id,item_id)
  SELECT r.owner_id,r.extraction_id,r.id,r.item_id FROM public.extraction_results r
  WHERE r.id=p_result AND EXISTS(SELECT FROM public.space_saved_items m
    WHERE (m.owner_id,m.item_id)=(r.owner_id,r.item_id))
  ON CONFLICT(owner_id,result_id) DO UPDATE SET status='pending',attempts=0,available_at=clock_timestamp(),
    last_error=NULL,updated_at=clock_timestamp()
  WHERE content_derivation_jobs.status='cancelled'
$$;

CREATE FUNCTION extraction_lease.enqueue_result_derivation()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
  PERFORM extraction_lease.queue_derivation(NEW.id);
  RETURN NEW;
END
$$;

CREATE FUNCTION extraction_lease.enqueue_reused_derivation()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE result_id uuid;
BEGIN
  SELECT coalesce(NEW.pinned_result_id,e.current_result_id) INTO result_id
  FROM public.extraction_identities e WHERE (e.owner_id,e.id)=(NEW.owner_id,NEW.extraction_id);
  IF result_id IS NOT NULL THEN PERFORM extraction_lease.queue_derivation(result_id); END IF;
  RETURN NEW;
END
$$;

CREATE FUNCTION extraction_lease.cancel_derivation()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
  UPDATE public.content_derivation_jobs j SET status='cancelled',processor_login=NULL,capability_digest=NULL,
    lease_expires_at=NULL,last_error='no_space_membership',updated_at=clock_timestamp()
  WHERE (j.owner_id,j.item_id)=(OLD.owner_id,OLD.item_id) AND j.status IN ('pending','running')
    AND NOT EXISTS (SELECT FROM public.space_saved_items m WHERE (m.owner_id,m.item_id)=(j.owner_id,j.item_id));
  RETURN OLD;
END
$$;

CREATE FUNCTION extraction_lease.lock_derivation(p_job uuid,p_generation bigint,p_capability bytea)
RETURNS public.content_derivation_jobs LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.content_derivation_jobs;
BEGIN
  SELECT d.* INTO j FROM public.content_derivation_jobs d WHERE d.id=p_job AND d.status='running'
    AND d.processor_login=session_user AND d.generation=p_generation AND octet_length(p_capability)=32
    AND d.capability_digest=extraction_lease.capability_hash(p_job,p_generation,session_user,p_capability)
    FOR UPDATE;
  IF NOT FOUND OR j.lease_expires_at<=clock_timestamp() OR NOT EXISTS
    (SELECT FROM public.space_saved_items m WHERE (m.owner_id,m.item_id)=(j.owner_id,j.item_id)) THEN
    RAISE EXCEPTION 'Invalid or expired derivation assignment' USING ERRCODE='42501';
  END IF;
  RETURN j;
END
$$;

CREATE FUNCTION extraction_lease.claim_derivation()
RETURNS TABLE(job_id uuid,generation bigint,capability bytea)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.content_derivation_jobs;
BEGIN
  SELECT d.* INTO j FROM public.content_derivation_jobs d
  WHERE ((d.status='pending' AND d.available_at<=clock_timestamp()) OR
    (d.status='running' AND d.lease_expires_at<=clock_timestamp()))
    AND EXISTS(SELECT FROM public.space_saved_items m WHERE (m.owner_id,m.item_id)=(d.owner_id,d.item_id))
  ORDER BY d.created_at,d.id FOR UPDATE SKIP LOCKED LIMIT 1;
  IF NOT FOUND THEN RETURN; END IF;
  IF j.attempts>=5 THEN
    UPDATE public.content_derivation_jobs SET status='dead',processor_login=NULL,capability_digest=NULL,
      lease_expires_at=NULL,last_error='retry_limit',updated_at=clock_timestamp() WHERE id=j.id;
    RETURN;
  END IF;
  job_id:=j.id; generation:=j.generation+1; capability:=public.gen_random_bytes(32);
  UPDATE public.content_derivation_jobs SET status='running',attempts=j.attempts+1,generation=claim_derivation.generation,
    processor_login=session_user,capability_digest=extraction_lease.capability_hash(j.id,claim_derivation.generation,session_user,capability),
    lease_expires_at=clock_timestamp()+interval '2 minutes',updated_at=clock_timestamp() WHERE id=j.id;
  RETURN NEXT;
END
$$;

CREATE FUNCTION extraction_lease.derivation_input(p_job uuid,p_generation bigint,p_capability bytea)
RETURNS TABLE(stage text,source_text text) LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.content_derivation_jobs;
BEGIN
  j:=extraction_lease.lock_derivation(p_job,p_generation,p_capability);
  RETURN QUERY SELECT j.stage,CASE WHEN j.chunk_set_id IS NULL THEN
    coalesce(nullif(r.extracted_text,''),r.data #>> '{data,markdown}',r.data->>'markdown') END
  FROM public.extraction_results r WHERE (r.owner_id,r.id)=(j.owner_id,j.result_id);
END
$$;

CREATE FUNCTION extraction_lease.store_derivation_chunks(p_job uuid,p_generation bigint,p_capability bytea,p_chunks jsonb)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.content_derivation_jobs; source_text text; set_id uuid; c record;
  previous_end integer:=0; expected_ordinal integer:=0;
BEGIN
  j:=extraction_lease.lock_derivation(p_job,p_generation,p_capability);
  IF j.chunk_set_id IS NOT NULL THEN RETURN j.chunk_set_id; END IF;
  SELECT coalesce(nullif(r.extracted_text,''),r.data #>> '{data,markdown}',r.data->>'markdown')
    INTO source_text FROM public.extraction_results r WHERE (r.owner_id,r.id)=(j.owner_id,j.result_id);
  IF source_text IS NULL OR source_text !~ '[^[:space:]]' THEN
    UPDATE public.content_derivation_jobs SET status='skipped',processor_login=NULL,capability_digest=NULL,
      lease_expires_at=NULL,last_error='no_text',updated_at=clock_timestamp() WHERE id=j.id;
    RETURN NULL;
  END IF;
  PERFORM pg_advisory_xact_lock(hashtextextended(j.result_id::text||':paragraph-spans-v1:1600',1));
  SELECT id INTO set_id FROM public.content_chunk_sets
    WHERE owner_id=j.owner_id AND result_id=j.result_id AND chunk_version='paragraph-spans-v1:1600';
  IF NOT FOUND THEN
    IF jsonb_typeof(p_chunks) IS DISTINCT FROM 'array' OR jsonb_array_length(p_chunks)=0 THEN
      RAISE EXCEPTION 'Invalid chunk list' USING ERRCODE='22023';
    END IF;
    INSERT INTO public.content_chunk_sets(owner_id,extraction_id,result_id,chunk_version)
      VALUES(j.owner_id,j.extraction_id,j.result_id,'paragraph-spans-v1:1600') RETURNING id INTO set_id;
    FOR c IN SELECT * FROM jsonb_to_recordset(p_chunks) AS x(ordinal integer,start_offset integer,end_offset integer)
      ORDER BY ordinal LOOP
      IF c.ordinal IS DISTINCT FROM expected_ordinal OR c.start_offset IS NULL OR c.end_offset IS NULL
        OR c.start_offset<previous_end OR c.end_offset<=c.start_offset OR c.end_offset-c.start_offset>1600
        OR c.end_offset>length(source_text) OR substring(source_text from previous_end+1 for c.start_offset-previous_end) ~ '[^[:space:]]' THEN
        RAISE EXCEPTION 'Invalid chunk offsets' USING ERRCODE='22023';
      END IF;
      INSERT INTO public.content_chunks(owner_id,chunk_set_id,ordinal,start_offset,end_offset,content,content_sha256)
        SELECT j.owner_id,set_id,c.ordinal,c.start_offset,c.end_offset,t,
          encode(sha256(convert_to(t,'UTF8')),'hex')
        FROM (SELECT substring(source_text from c.start_offset+1 for c.end_offset-c.start_offset) AS t) s;
      previous_end:=c.end_offset; expected_ordinal:=expected_ordinal+1;
    END LOOP;
    IF substring(source_text from previous_end+1) ~ '[^[:space:]]' THEN
      RAISE EXCEPTION 'Incomplete chunk coverage' USING ERRCODE='22023';
    END IF;
  END IF;
  UPDATE public.content_derivation_jobs SET chunk_set_id=set_id,stage='embedding',updated_at=clock_timestamp() WHERE id=j.id;
  RETURN set_id;
END
$$;

CREATE FUNCTION extraction_lease.derivation_batch(p_job uuid,p_generation bigint,p_capability bytea)
RETURNS TABLE(chunk_id uuid,content text) LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.content_derivation_jobs;
BEGIN
  j:=extraction_lease.lock_derivation(p_job,p_generation,p_capability);
  IF j.chunk_set_id IS NULL THEN RAISE EXCEPTION 'Chunks not prepared' USING ERRCODE='22023'; END IF;
  UPDATE public.content_derivation_jobs SET lease_expires_at=clock_timestamp()+interval '2 minutes',updated_at=clock_timestamp() WHERE id=j.id;
  RETURN QUERY SELECT c.id,c.content FROM public.content_chunks c
    WHERE (c.owner_id,c.chunk_set_id)=(j.owner_id,j.chunk_set_id) AND NOT EXISTS
      (SELECT FROM public.chunk_embeddings e WHERE (e.owner_id,e.chunk_id)=(c.owner_id,c.id)
        AND e.model='openai/text-embedding-3-small' AND e.embedding_version='openrouter-v1')
    ORDER BY c.ordinal LIMIT 16;
END
$$;

CREATE FUNCTION extraction_lease.store_derivation_embeddings(p_job uuid,p_generation bigint,p_capability bytea,p_vectors jsonb)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.content_derivation_jobs; v record;
BEGIN
  j:=extraction_lease.lock_derivation(p_job,p_generation,p_capability);
  IF jsonb_typeof(p_vectors) IS DISTINCT FROM 'array' OR jsonb_array_length(p_vectors) NOT BETWEEN 1 AND 16 THEN
    RAISE EXCEPTION 'Invalid vector batch' USING ERRCODE='22023';
  END IF;
  FOR v IN SELECT * FROM jsonb_to_recordset(p_vectors) AS x(chunk_id uuid,embedding jsonb) LOOP
    IF NOT EXISTS (SELECT FROM public.content_chunks c
        WHERE (c.owner_id,c.chunk_set_id,c.id)=(j.owner_id,j.chunk_set_id,v.chunk_id))
      OR jsonb_typeof(v.embedding) IS DISTINCT FROM 'array' OR jsonb_array_length(v.embedding)<>1536 THEN
      RAISE EXCEPTION 'Invalid chunk or embedding dimension' USING ERRCODE='22023';
    END IF;
    INSERT INTO public.chunk_embeddings(owner_id,chunk_id,model,embedding_version,embedding)
      VALUES(j.owner_id,v.chunk_id,'openai/text-embedding-3-small','openrouter-v1',v.embedding::text::public.vector)
      ON CONFLICT DO NOTHING;
  END LOOP;
END
$$;

CREATE FUNCTION extraction_lease.finish_derivation(p_job uuid,p_generation bigint,p_capability bytea)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.content_derivation_jobs;
BEGIN
  j:=extraction_lease.lock_derivation(p_job,p_generation,p_capability);
  IF j.chunk_set_id IS NULL OR EXISTS(SELECT FROM public.content_chunks c
    WHERE (c.owner_id,c.chunk_set_id)=(j.owner_id,j.chunk_set_id) AND NOT EXISTS(
      SELECT FROM public.chunk_embeddings e WHERE (e.owner_id,e.chunk_id)=(c.owner_id,c.id)
      AND e.model='openai/text-embedding-3-small' AND e.embedding_version='openrouter-v1')) THEN
    RAISE EXCEPTION 'Derivation incomplete' USING ERRCODE='22023';
  END IF;
  UPDATE public.content_derivation_jobs SET status='completed',stage='indexed',processor_login=NULL,
    capability_digest=NULL,lease_expires_at=NULL,last_error=NULL,updated_at=clock_timestamp() WHERE id=j.id;
END
$$;

CREATE FUNCTION extraction_lease.fail_derivation(p_job uuid,p_generation bigint,p_capability bytea,p_retry boolean)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.content_derivation_jobs;
BEGIN
  j:=extraction_lease.lock_derivation(p_job,p_generation,p_capability);
  UPDATE public.content_derivation_jobs SET status=CASE WHEN p_retry AND attempts<5 THEN 'pending' ELSE 'dead' END,
    processor_login=NULL,capability_digest=NULL,lease_expires_at=NULL,last_error='derivation_failed',
    available_at=clock_timestamp()+make_interval(secs=>least(3600,30*power(2,attempts)::int)),
    updated_at=clock_timestamp() WHERE id=j.id;
END
$$;

REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA extraction_lease FROM PUBLIC;
GRANT EXECUTE ON FUNCTION extraction_lease.claim_derivation(),extraction_lease.derivation_input(uuid,bigint,bytea),
  extraction_lease.store_derivation_chunks(uuid,bigint,bytea,jsonb),extraction_lease.derivation_batch(uuid,bigint,bytea),
  extraction_lease.store_derivation_embeddings(uuid,bigint,bytea,jsonb),
  extraction_lease.finish_derivation(uuid,bigint,bytea),extraction_lease.fail_derivation(uuid,bigint,bytea,boolean)
  TO contexo_derivation_scope;
RESET ROLE;

CREATE TRIGGER enqueue_result_derivation AFTER INSERT ON public.extraction_results
  FOR EACH ROW EXECUTE FUNCTION extraction_lease.enqueue_result_derivation();
CREATE TRIGGER enqueue_reused_derivation AFTER INSERT OR UPDATE ON public.space_item_extraction_states
  FOR EACH ROW EXECUTE FUNCTION extraction_lease.enqueue_reused_derivation();
CREATE TRIGGER cancel_derivation AFTER DELETE ON public.space_saved_items
  FOR EACH ROW EXECUTE FUNCTION extraction_lease.cancel_derivation();
CREATE TRIGGER notify_derivation_status AFTER INSERT OR UPDATE ON public.content_derivation_jobs
  FOR EACH STATEMENT EXECUTE FUNCTION public.notify_space_extraction_change();

INSERT INTO public.schema_migrations(version) VALUES ('052_automatic_derivation');
COMMIT;
