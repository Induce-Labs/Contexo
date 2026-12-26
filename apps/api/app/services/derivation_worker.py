"""Lease-scoped background worker for automatically queued extraction results."""

from __future__ import annotations

import argparse
import logging
from threading import Event

import httpx
import psycopg
from psycopg.types.json import Jsonb

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.services.embeddings import (
    EmbeddingConfig,PartialEmbeddingBatch,group_input_texts,request_embeddings,retry_after_seconds,
)
from app.services.hierarchical_chunking import ChunkConfig, build_chunks
from app.services.scoped_extraction import Assignment, query
from app.services import wakeup

LOG = logging.getLogger(__name__)


def _batch(dsn, assignment):
    with psycopg.connect(dsn,connect_timeout=10,prepare_threshold=None) as conn:
        conn.execute("SET LOCAL statement_timeout = '15s'")
        return conn.execute("select * from extraction_lease.derivation_batch(%s,%s,%s)",assignment.params).fetchall()


def claim(dsn):
    row = query(dsn,"select * from extraction_lease.claim_derivation()")
    return Assignment(row[0],row[1],bytes(row[2])) if row else None


def process(dsn, assignment, *, api_key, config=ChunkConfig(), embedding=EmbeddingConfig()):
    params = assignment.params
    try:
        stage,text,document = query(dsn,"select * from extraction_lease.hierarchical_derivation_input(%s,%s,%s)",params)
        bound = EmbeddingConfig(*query(dsn,"select * from extraction_lease.bind_embedding_configuration(%s,%s,%s,%s,%s,%s,%s)",
                                       (*params,*embedding.key)))
        if bound.provider != embedding.provider:
            api_key = bound.credential(get_settings())
        if not api_key:
            raise ValueError("Configured embedding provider credential unavailable")
        if stage == "chunking":
            chunks = build_chunks(document,text,config)
            (set_id,) = query(dsn,"select extraction_lease.store_hierarchical_chunks(%s,%s,%s,%s,%s)",
                              (*params,config.version,Jsonb(chunks)))
            if set_id is None:
                return

        with httpx.Client(timeout=45,trust_env=False) as client:
            while True:
                rows = _batch(dsn,assignment)
                if not rows:
                    query(dsn,"select extraction_lease.finish_derivation(%s,%s,%s)",params)
                    return
                groups = group_input_texts(rows)
                partial = None
                try:
                    vectors = dict(enumerate(request_embeddings(client,api_key,list(groups),bound)))
                except PartialEmbeddingBatch as exc:
                    vectors,partial = exc.vectors,exc
                payload = [{"chunk_id":str(chunk_id),"embedding":vectors[index]}
                           for index,ids in enumerate(groups.values()) if index in vectors for chunk_id in ids]
                if payload:
                    query(dsn,"select extraction_lease.store_derivation_embeddings(%s,%s,%s,%s)",
                          (*params,Jsonb(payload)))
                if partial:
                    raise partial
    except psycopg.errors.InsufficientPrivilege:
        # An expired or cancelled assignment must never write again.
        return
    except Exception as exc:
        LOG.warning("Derivation failed (%s)",type(exc).__name__)
        try:
            if isinstance(exc,httpx.HTTPStatusError) and exc.response.status_code==429:
                query(dsn,"select extraction_lease.retry_embedding_job(%s,%s,%s,%s)",
                      (*params,retry_after_seconds(exc.response)))
            else:
                query(dsn,"select extraction_lease.fail_derivation(%s,%s,%s,%s)",(*params,True))
        except psycopg.errors.InsufficientPrivilege:
            pass


def run_once(dsn, api_key, config=ChunkConfig(), embedding=EmbeddingConfig()):
    assignment = claim(dsn)
    if not assignment:
        return False
    process(dsn,assignment,api_key=api_key,config=config,embedding=embedding)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once",action="store_true",help="Process at most one ready job")
    parser.add_argument("--parent-tokens",type=int,default=1500)
    parser.add_argument("--child-tokens",type=int,default=500)
    parser.add_argument("--overlap-tokens",type=int,default=64)
    args = parser.parse_args()
    try:
        config = ChunkConfig(args.parent_tokens,args.child_tokens,args.overlap_tokens)
    except ValueError as exc:
        parser.error(str(exc))
    settings = get_settings()
    embedding = EmbeddingConfig.from_settings(settings)
    key = embedding.credential(settings)
    if not settings.derivation_database_url or not key:
        parser.error("DERIVATION_DATABASE_URL and the configured provider API key are required")
    if args.once:
        run_once(settings.derivation_database_url,key,config,embedding)
        return
    if settings.worker_dispatch_mode == "event":
        configure_logging(debug=settings.debug)
        dsn = settings.derivation_database_url
        drainer = wakeup.Drainer(
            lambda: run_once(dsn, key, config, embedding),
            lambda: wakeup.seconds_until_due(lambda statement: query(dsn, statement), "derivation_next_due"),
            name="derivation")
        wakeup.serve_wake(settings.worker_wake_host, settings.worker_wake_port,
                          settings.worker_wake_token, drainer.wake)
        drainer.run()
        return
    stop = Event()
    while True:
        try:
            worked = run_once(settings.derivation_database_url,key,config,embedding)
        except (psycopg.Error,httpx.HTTPError) as exc:
            LOG.warning("Derivation worker iteration failed (%s)",type(exc).__name__)
            worked = False
        stop.wait(0.25 if worked else 3)


if __name__ == "__main__":
    main()
