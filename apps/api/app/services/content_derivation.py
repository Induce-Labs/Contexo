"""Versioned derivation from immutable extraction results.

These operations use a tenant-scoped connection. They never resolve or acquire
the original source, and can be invoked independently of extraction.
"""

from __future__ import annotations

import argparse
import hashlib
from uuid import UUID

import httpx

from app.core.errors import NotFoundError
from app.services.embeddings import EmbeddingConfig, request_embeddings as _request_embeddings

EMBEDDING_MODEL = "openai/text-embedding-3-small"
EMBEDDING_DIMENSIONS = 1536
EMBEDDING_VERSION = "openrouter-v1"
EMBEDDING_ENDPOINT = "https://openrouter.ai/api/v1/embeddings"


def _source(conn, result_id: UUID):
    return conn.execute("""SELECT r.owner_id,r.extraction_id,
            COALESCE(NULLIF(r.extracted_text,''),r.data #>> '{data,markdown}',r.data->>'markdown') AS text
        FROM extraction_results r
        WHERE r.id=%s AND EXISTS (
            SELECT 1 FROM space_item_extraction_states s
            JOIN space_saved_items m ON (m.owner_id,m.space_id,m.item_id)=(s.owner_id,s.space_id,s.item_id)
            WHERE (s.owner_id,s.extraction_id,s.item_id)=(r.owner_id,r.extraction_id,r.item_id))
        """,(result_id,)).fetchone()


def _text_spans(text: str, max_chars: int):
    """Bounded paragraph-aware first-stage spans with exact character offsets."""
    start = 0
    while start < len(text):
        end = min(start + max_chars,len(text))
        if end < len(text):
            boundary = text.rfind("\n",start + max_chars // 2,end)
            if boundary >= 0:
                end = boundary + 1
        if text[start:end].strip():
            yield start,end,text[start:end]
        start = end


def rechunk(conn, result_id: UUID, *, max_chars: int = 1600) -> UUID:
    """Create or reuse one immutable chunk version for a stored result."""
    if not 100 <= max_chars <= 1800:
        raise ValueError("max_chars must be between 100 and 1800")
    version = f"paragraph-spans-v1:{max_chars}"
    with conn.transaction():
        source = _source(conn,result_id)
        if not source:
            raise NotFoundError("Extraction result is unavailable in your Spaces.")
        if not source["text"] or not source["text"].strip():
            raise ValueError("Extraction result contains no text")
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,1))",(f"{result_id}:{version}",))
        row = conn.execute("""INSERT INTO content_chunk_sets(owner_id,extraction_id,result_id,chunk_version)
            VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id""",
            (source["owner_id"],source["extraction_id"],result_id,version)).fetchone()
        if row is None:
            return conn.execute("""SELECT id FROM content_chunk_sets WHERE owner_id=%s AND result_id=%s AND chunk_version=%s""",
                (source["owner_id"],result_id,version)).fetchone()["id"]
        chunk_set_id = row["id"]
        with conn.cursor() as cur:
            cur.executemany("""INSERT INTO content_chunks(owner_id,chunk_set_id,ordinal,start_offset,end_offset,content,content_sha256)
                VALUES(%s,%s,%s,%s,%s,%s,%s)""",[
                (source["owner_id"],chunk_set_id,ordinal,start,end,text,hashlib.sha256(text.encode()).hexdigest())
                for ordinal,(start,end,text) in enumerate(_text_spans(source["text"],max_chars))
            ])
        return chunk_set_id


def reembed(conn, chunk_set_id: UUID, *, api_key: str, embedding_version: str = EMBEDDING_VERSION,
            config: EmbeddingConfig | None = None) -> int:
    """Embed missing chunks for one independent model/configuration version."""
    if not api_key or not embedding_version or len(embedding_version)>100:
        raise ValueError("Embedding key and version are required")
    config = config or EmbeddingConfig(version=embedding_version)
    inserted = 0
    with httpx.Client(timeout=45,trust_env=False) as client:
        while True:
            with conn.transaction():
                chunk_set = conn.execute("SELECT owner_id,result_id FROM content_chunk_sets WHERE id=%s",(chunk_set_id,)).fetchone()
                if not chunk_set or not _source(conn,chunk_set["result_id"]):
                    raise NotFoundError("Chunk set is unavailable in your Spaces.")
                conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,2))",
                             (f"{chunk_set_id}:{config.key}",))
                inserted += conn.execute("SELECT public.reuse_chunk_embeddings(%s,%s,%s,%s,%s,%s) AS count",
                    (chunk_set["owner_id"],chunk_set_id,*config.key)).fetchone()["count"]
                rows = conn.execute("""SELECT c.id,c.content FROM content_chunks c
                    WHERE c.owner_id=%s AND c.chunk_set_id=%s AND c.kind='child' AND NOT EXISTS (
                        SELECT 1 FROM chunk_embeddings e WHERE (e.owner_id,e.chunk_id)=(c.owner_id,c.id)
                            AND (e.provider,e.model,e.dimensions,e.embedding_version)=(%s,%s,%s,%s))
                    ORDER BY c.ordinal LIMIT 16""",
                    (chunk_set["owner_id"],chunk_set_id,*config.key)).fetchall()
                if not rows:
                    return inserted
                vectors = _request_embeddings(client,api_key,[row["content"] for row in rows],config)
                if not _source(conn,chunk_set["result_id"]):
                    raise NotFoundError("Chunk set is unavailable in your Spaces.")
                with conn.cursor() as cur:
                    cur.executemany("""INSERT INTO chunk_embeddings(owner_id,chunk_id,provider,model,dimensions,embedding_version,embedding)
                        VALUES(%s,%s,%s,%s,%s,%s,%s::vector) ON CONFLICT DO NOTHING""",[
                        (chunk_set["owner_id"],row["id"],*config.key,
                         "[" + ",".join(str(value) for value in vector) + "]")
                        for row,vector in zip(rows,vectors)
                    ])
                    inserted += cur.rowcount


def main():
    """Trusted maintenance entry point for explicit, owner-scoped derivation."""
    from app.core.config import get_settings
    from app.core.db import get_connection, reset_auth_subject, set_auth_subject

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--subject",required=True,help="Verified owner subject supplied by a trusted operator")
    operations = parser.add_subparsers(dest="operation",required=True)
    chunk_parser = operations.add_parser("rechunk")
    chunk_parser.add_argument("result_id",type=UUID)
    chunk_parser.add_argument("--max-chars",type=int,default=1600)
    hierarchy_parser = operations.add_parser("rechunk-hierarchical")
    hierarchy_parser.add_argument("result_id",type=UUID)
    embedding_parser = operations.add_parser("reembed")
    embedding_parser.add_argument("chunk_set_id",type=UUID)
    embedding_parser.add_argument("--version")
    args = parser.parse_args()
    settings = get_settings()
    if not settings.rls_enabled or not settings.database_api_url:
        parser.error("RLS_ENABLED and DATABASE_API_URL are required")
    if args.operation=="reembed":
        config = EmbeddingConfig.from_settings(settings)
        if args.version:
            config = EmbeddingConfig(config.provider,config.model,config.dimensions,args.version)
        key = config.credential(settings)
        if not key:
            parser.error("The configured embedding provider requires its API key")
    token = set_auth_subject(args.subject)
    try:
        with get_connection() as conn:
            if args.operation=="rechunk":
                result = rechunk(conn,args.result_id,max_chars=args.max_chars)
            elif args.operation=="rechunk-hierarchical":
                result = conn.execute("SELECT extraction_lease.requeue_hierarchical_derivation(%s) AS queued",
                                      (args.result_id,)).fetchone()["queued"]
            else:
                result = reembed(conn,args.chunk_set_id,api_key=key,config=config)
        print(result)
    finally:
        reset_auth_subject(token)


if __name__=="__main__":
    main()
