BEGIN;
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE public.content_chunk_sets (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id uuid NOT NULL,
  extraction_id uuid NOT NULL,
  result_id uuid NOT NULL,
  chunk_version text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (owner_id,id),
  UNIQUE (owner_id,result_id,chunk_version),
  FOREIGN KEY (owner_id,extraction_id,result_id)
    REFERENCES public.extraction_results(owner_id,extraction_id,id) ON DELETE RESTRICT
);

CREATE TABLE public.content_chunks (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id uuid NOT NULL,
  chunk_set_id uuid NOT NULL,
  ordinal integer NOT NULL CHECK (ordinal>=0),
  start_offset integer NOT NULL CHECK (start_offset>=0),
  end_offset integer NOT NULL CHECK (end_offset>start_offset),
  content text NOT NULL CHECK (length(content)>0),
  content_sha256 text NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
  UNIQUE (owner_id,id),
  UNIQUE (owner_id,chunk_set_id,ordinal),
  FOREIGN KEY (owner_id,chunk_set_id)
    REFERENCES public.content_chunk_sets(owner_id,id) ON DELETE RESTRICT
);

CREATE TABLE public.chunk_embeddings (
  owner_id uuid NOT NULL,
  chunk_id uuid NOT NULL,
  model text NOT NULL,
  embedding_version text NOT NULL,
  embedding vector(1536) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (owner_id,chunk_id,model,embedding_version),
  FOREIGN KEY (owner_id,chunk_id)
    REFERENCES public.content_chunks(owner_id,id) ON DELETE RESTRICT
);

ALTER TABLE public.content_chunk_sets ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.content_chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.chunk_embeddings ENABLE ROW LEVEL SECURITY;
CREATE POLICY chunk_set_owner ON public.content_chunk_sets TO contexo_api
  USING (owner_id=public.app_current_owner_id()) WITH CHECK (owner_id=public.app_current_owner_id());
CREATE POLICY chunk_owner ON public.content_chunks TO contexo_api
  USING (owner_id=public.app_current_owner_id()) WITH CHECK (owner_id=public.app_current_owner_id());
CREATE POLICY embedding_owner ON public.chunk_embeddings TO contexo_api
  USING (owner_id=public.app_current_owner_id()) WITH CHECK (owner_id=public.app_current_owner_id());
GRANT SELECT,INSERT ON public.content_chunk_sets,public.content_chunks,public.chunk_embeddings TO contexo_api;

INSERT INTO public.schema_migrations(version) VALUES ('051_versioned_content_derivation');
COMMIT;
