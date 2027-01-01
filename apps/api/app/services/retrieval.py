"""Space-scoped search and evidence expansion shared by API and MCP adapters."""
from dataclasses import dataclass
from datetime import date
import math
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.errors import NotFoundError
from app.services import pipeline_status
from app.services.embeddings import EmbeddingConfig, request_embeddings

_MCP_SEMANTIC_FALLBACK_THRESHOLD = 0.32
_MCP_RELATED_SOURCE_THRESHOLD = 0.32
_MCP_RERANK_RELATED_SOURCE_THRESHOLD = 0.20
_MCP_WEAK_SEMANTIC_LIMIT = 2
_RERANK_CANDIDATE_LIMIT = 40


class SearchQuery(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True,extra="forbid")
    query: str = Field(min_length=1,max_length=2000)
    search_mode: Literal["hybrid", "semantic"] = "hybrid"
    limit: int = Field(default=6,ge=1,le=20)
    source_type: str | None = Field(default=None,max_length=40)
    content_type: str | None = Field(default=None,max_length=40)
    item_id: UUID | None = None
    source_url: str | None = Field(default=None,max_length=2048)
    date_from: date | None = None
    date_to: date | None = None

    @model_validator(mode="after")
    def valid_dates(self):
        if self.date_from and self.date_to and self.date_from>self.date_to:
            raise ValueError("date_from must precede date_to")
        return self


class SearchRequest(SearchQuery):
    space_ids: list[UUID] = Field(min_length=1,max_length=10)


@dataclass(frozen=True)
class RetrievalConfig:
    semantic_threshold: float = 0.48
    lexical_weight: float = 1.0
    semantic_weight: float = 1.0
    candidate_limit: int = 40
    passage_chars: int = 1200
    response_chars: int = 6000
    expansion_chars: int = 3500

    @classmethod
    def from_settings(cls,settings):
        return cls(settings.retrieval_semantic_threshold,settings.retrieval_lexical_weight,
                   settings.retrieval_semantic_weight,settings.retrieval_candidate_limit,
                   settings.retrieval_passage_chars,settings.retrieval_response_chars,
                   settings.retrieval_expansion_chars)


# Match ownership again in the query itself. The existing index scope
# resolves only current/pinned results with active Space membership.
_SCOPE = """
    SELECT sc.chunk_id,sc.chunk_set_id,sc.item_id,s.owner_id,
           array_agg(DISTINCT s.id ORDER BY s.id) AS space_ids
    FROM spaces s CROSS JOIN LATERAL public.space_indexed_children(s.owner_id,s.id) sc
    WHERE s.id=ANY(%(spaces)s::uuid[]) AND s.user_id=%(user)s
    GROUP BY sc.chunk_id,sc.chunk_set_id,sc.item_id,s.owner_id
"""
_SOURCE = """
    JOIN content_chunks c ON (c.owner_id,c.id)=(s.owner_id,s.chunk_id)
    JOIN content_chunk_sets cs ON (cs.owner_id,cs.id)=(s.owner_id,s.chunk_set_id)
    JOIN extraction_results r ON (r.owner_id,r.id)=(cs.owner_id,cs.result_id)
    JOIN extraction_identities x ON (x.owner_id,x.id)=(r.owner_id,r.extraction_id)
    JOIN saved_items i ON (i.owner_id,i.id)=(s.owner_id,s.item_id)
    JOIN content_versions v ON (v.owner_id,v.id)=(r.owner_id,r.content_version_id)
"""
# Identical files share one result, produced by whichever item was processed. Its IDs, title, file name and
# address describe that item, so unless that item is filed in a Space this request is reading (or it is the
# item being read), the reader shows its own instead. A deleted producer is filed nowhere.
_PRODUCER_HIDDEN = """(r.item_id IS DISTINCT FROM s.item_id AND NOT EXISTS(SELECT 1 FROM space_saved_items pm
    WHERE (pm.owner_id,pm.item_id)=(r.owner_id,r.item_id) AND pm.space_id=ANY(%(spaces)s::uuid[])))"""
# The reader's own version of the shared input.
_OWN_VERSION = """FROM extraction_input_bindings own JOIN content_versions ov
        ON (ov.owner_id,ov.item_id,ov.id)=(own.owner_id,own.item_id,own.content_version_id)
    WHERE (own.owner_id,own.extraction_id,own.item_id)=(r.owner_id,r.extraction_id,s.item_id)
    ORDER BY ov.version_no DESC LIMIT 1"""
_URL = f"""CASE WHEN {_PRODUCER_HIDDEN} THEN i.source_url
    ELSE coalesce(r.normalized_content#>>'{{source,original_url}}',v.source_url,i.source_url) END"""
_PUBLISHED = """coalesce(c.source_locator->>'published_at',
        r.normalized_content#>>'{source,metadata,published_at}', r.data#>>'{source,published_at}')"""
_META = f"""
    s.chunk_id,s.item_id,c.chunk_set_id,c.parent_chunk_id,c.ordinal,c.content_sha256,
    CASE WHEN {_PRODUCER_HIDDEN} THEN (SELECT ov.id {_OWN_VERSION}) ELSE r.content_version_id END AS content_version_id,
    r.outcome,CASE WHEN {_PRODUCER_HIDDEN} THEN s.item_id ELSE r.item_id END AS extracted_item_id,
    r.provenance_status,x.extraction_type,
    left(CASE WHEN {_PRODUCER_HIDDEN} THEN i.title
         ELSE coalesce(r.normalized_content#>>'{{source,title}}',r.data#>>'{{source,title}}',i.title) END,350) AS title,
    left({_URL},2048) AS source_url,
    CASE WHEN {_PRODUCER_HIDDEN} THEN (SELECT ov.input_manifest_id {_OWN_VERSION}) ELSE v.input_manifest_id END
        AS input_manifest_id,
    left(CASE WHEN {_PRODUCER_HIDDEN} THEN (SELECT a.metadata->>'original_filename' FROM uploaded_assets a
              WHERE a.item_id=i.id LIMIT 1)
         ELSE coalesce(r.filename,r.data#>>'{{document,filename}}') END,350) AS filename,
    left(coalesce(r.normalized_content#>>'{{source,metadata,author}}',r.data#>>'{{source,author}}',
         r.data#>>'{{document,metadata,author}}',
         (SELECT coalesce(b#>>'{{structure,author,name}}',b#>>'{{structure,author,handle}}')
          FROM jsonb_array_elements(coalesce(r.normalized_content->'blocks','[]'::jsonb)) AS a(b)
          WHERE b->>'kind'='post' AND (b#>>'{{structure,id}}'=c.source_locator->>'post_id'
            OR b#>>'{{structure,url}}'=c.source_locator->>'post_url') LIMIT 1),
         c.source_locator#>>'{{profile,name}}'),350) AS author,
    left({_PUBLISHED},100) AS published_at,c.source_locator,
    left(c.content,%(passage_chars)s) AS passage,char_length(c.content)>%(passage_chars)s AS truncated
"""


def _scope(conn,user_id,space_ids,*,allow_all=False):
    unique=list(dict.fromkeys(space_ids))
    if not allow_all and not 1<=len(unique)<=10:
        raise ValueError("Provide between one and ten Spaces")
    authorized=conn.execute("SELECT id,name FROM spaces WHERE user_id=%s AND id=ANY(%s::uuid[])",
                            (user_id,unique)).fetchall() if unique else []
    if len(authorized)!=len(unique):
        raise NotFoundError("One or more Spaces are unavailable")
    params={"user":user_id,"spaces":unique}
    if allow_all:
        params["spaces_by_id"]={row["id"]:row["name"][:200] for row in authorized}
    return params


def _safe_url(value):
    if isinstance(value,str):
        try:
            parsed=urlsplit(value[:2048])
            if parsed.scheme in {"http","https"} and parsed.hostname and not parsed.username:
                return value[:2048]
        except ValueError:
            pass
    return None


def _locator(value):
    value=value or {}
    fields=("page","slide","chapter","sheet","origin","ocr_block","ocr_line","start","end","startTime",
            "endTime","startMs","endMs","timestamp","offset","duration","post_id","published_at","block")
    clean={k:v[:160] if isinstance(v,str) else v for k,v in value.items()
           if k in fields and isinstance(v,(str,int,float))}
    clean["headings"]=[entry[:160] for entry in (value.get("headings") or [])[:6] if isinstance(entry,str)]
    clean["post_url"]=_safe_url(value.get("post_url"))
    profile=value.get("profile")
    if isinstance(profile,dict):
        clean["profile"]={k:str(profile[k])[:160] for k in ("id","name","handle")
                          if isinstance(profile.get(k),(str,int))}
    return clean


def _evidence(row):
    locator=_locator(row["source_locator"])
    raw_locators=(row["source_locator"] or {}).get("blocks") or []
    # Preserve timestamp-bearing segments before trimming redundant line locators.
    blocks=[b for b in raw_locators if isinstance(b,dict)]
    blocks.sort(key=lambda b:b.get("origin")!="transcribed")
    locator["blocks"]=[_locator(block) for block in blocks[:8]]
    source={"title":row["title"],"type":row["extraction_type"],"url":_safe_url(row["source_url"]),
            "filename":row["filename"],"file_manifest_id":row["input_manifest_id"],
            "author":row["author"],"published_at":row["published_at"]}
    return {"evidence_id":row["chunk_id"],"item_id":row["item_id"],"content_version_id":row["content_version_id"],
            "extracted_item_id":row["extracted_item_id"],"source":source,"locator":locator,"passage":row["passage"],
            "passage_truncated":row["truncated"],"provenance":row["provenance_status"],
            "extraction_status":"partially_extracted" if row.get("outcome")=="partial" else "extracted",
            "evidence_kind":"source_passage","context_available":True,
            "missing_metadata":[k for k in ("title","author","published_at") if not source[k]]}


def _query_vector(query,settings,embedding):
    key=embedding.credential(settings)
    if not key:
        return None
    try:
        with httpx.Client(timeout=12,trust_env=False) as client:
            return request_embeddings(client,key,[query],embedding)[0]
    except (httpx.HTTPError,ValueError):
        return None


def _format_vector(vector):
    return "["+",".join(str(value) for value in vector)+"]" if vector is not None else None


def _rank(lexical,semantic,config):
    scores,signals={},{}
    for name,rows,weight in (("lexical",lexical,config.lexical_weight),("semantic",semantic,config.semantic_weight)):
        for rank,row in enumerate(rows,1):
            chunk=row["chunk_id"]
            scores[chunk]=scores.get(chunk,0)+weight/(60+rank)
            signals.setdefault(chunk,[]).append(name)
    order=sorted(scores,key=lambda chunk:(-scores[chunk],str(chunk)))
    return order,signals


def _rerank(query,order,rows,settings):
    candidates=[chunk for chunk in order if chunk in rows][:_RERANK_CANDIDATE_LIMIT]
    if not candidates:
        return {}
    if not settings.openrouter_api_key:
        return None
    try:
        with httpx.Client(timeout=12,trust_env=False) as client:
            response=client.post("https://openrouter.ai/api/v1/rerank",
                headers={"Authorization":f"Bearer {settings.openrouter_api_key}"},
                json={"model":settings.retrieval_rerank_model,"query":query,
                      "documents":[rows[chunk]["passage"] for chunk in candidates],
                      "top_n":len(candidates)})
            response.raise_for_status()
            payload=response.json()
        results=payload.get("results") if isinstance(payload,dict) else None
        if not isinstance(results,list):
            return None
        scores={}
        for hit in results:
            if not isinstance(hit,dict):
                return None
            index,score=hit.get("index"),hit.get("relevance_score")
            if type(index) is not int or not 0<=index<len(candidates) or type(score) not in (int,float):
                return None
            if not math.isfinite(score) or not 0<=score<=1 or candidates[index] in scores:
                return None
            scores[candidates[index]]=score
        return scores if len(scores)==len(candidates) else None
    except (httpx.HTTPError,ValueError):
        return None


def search(conn,user_id,request,settings,config):
    return _search(conn,_scope(conn,user_id,request.space_ids),request,settings,config)


def search_granted_spaces(conn,user_id,space_ids,request,settings,config):
    return _search(conn,_scope(conn,user_id,space_ids,allow_all=True),request,settings,config)


def _source_state(row):
    extraction=row.get("extraction") or []
    if not extraction and not pipeline_status.extractable(row["content_type"],has_url=bool(row.get("has_url")),
            has_saved_text=bool(row.get("has_saved_text")),has_file=bool(row.get("has_file"))):
        extraction=["nothing_to_extract"]
    state={"status":pipeline_status.source_status(row["searchable"],bool(row.get("partial")),extraction,
                                                  row.get("indexing") or [])}
    if not row["searchable"]:
        state["label"]="Not searchable"
    elif row.get("partial"):
        state["label"]="Partially extracted"
    return state


def list_space_sources(conn,user_id,space_ids,limit=50,offset=0):
    """List saved Space membership independently of extraction or relevance."""
    params=_scope(conn,user_id,space_ids,allow_all=True)
    params.update(limit=limit+1,offset=offset)
    rows=conn.execute("""WITH authorized_spaces AS (
      SELECT id,owner_id FROM spaces WHERE user_id=%(user)s AND id=ANY(%(spaces)s::uuid[])
    ), memberships AS (
      SELECT m.owner_id,m.item_id,array_agg(DISTINCT m.space_id ORDER BY m.space_id) AS space_ids
      FROM space_saved_items m JOIN authorized_spaces s ON (s.owner_id,s.id)=(m.owner_id,m.space_id)
      GROUP BY m.owner_id,m.item_id
    ), indexed AS (
      SELECT DISTINCT s.owner_id,c.item_id FROM authorized_spaces s
      CROSS JOIN LATERAL public.space_indexed_children(s.owner_id,s.id) c
    ), processing AS (
      SELECT sx.owner_id,sx.item_id,
        array_agg(CASE WHEN sx.status IN ('failed','pending') AND EXISTS(SELECT 1 FROM extraction_jobs j
            WHERE j.extraction_id=sx.extraction_id AND j.status='pending' AND j.attempts>0)
          THEN 'retrying' ELSE sx.status END) AS extraction,
        array_agg(CASE WHEN d.status='pending' AND d.attempts>0 THEN 'retrying' ELSE d.status END) AS indexing,
        bool_or(r.outcome='partial') AS partial
      FROM authorized_spaces s
      JOIN space_item_extraction_states sx ON (sx.owner_id,sx.space_id)=(s.owner_id,s.id)
      LEFT JOIN extraction_identities e ON (e.owner_id,e.id)=(sx.owner_id,sx.extraction_id)
      LEFT JOIN extraction_results r ON (r.owner_id,r.extraction_id)=(sx.owner_id,sx.extraction_id)
        AND r.id=coalesce(sx.pinned_result_id,e.current_result_id)
      LEFT JOIN content_derivation_jobs d ON (d.owner_id,d.result_id)=(r.owner_id,r.id)
      GROUP BY sx.owner_id,sx.item_id
    )
    SELECT i.id,i.title,i.content_type,i.source_url,m.space_ids,p.extraction,p.indexing,p.partial,
      (i.source_url IS NOT NULL) AS has_url,
      EXISTS(SELECT 1 FROM content_versions v WHERE v.owner_id=i.owner_id AND v.item_id=i.id
        AND btrim(coalesce(v.capture_metadata->>'text',''))<>'') AS has_saved_text,
      EXISTS(SELECT 1 FROM uploaded_assets a WHERE a.owner_id=i.owner_id AND a.item_id=i.id) AS has_file,
      EXISTS(SELECT 1 FROM indexed x WHERE (x.owner_id,x.item_id)=(i.owner_id,i.id)) AS searchable
    FROM memberships m JOIN saved_items i ON (i.owner_id,i.id)=(m.owner_id,m.item_id)
    LEFT JOIN processing p ON (p.owner_id,p.item_id)=(i.owner_id,i.id)
    WHERE i.user_id=%(user)s ORDER BY i.created_at DESC,i.id
    LIMIT %(limit)s OFFSET %(offset)s""",params).fetchall()
    result={"status":"ok","sources":[{"item_id":row["id"],"title":(row["title"] or "Untitled")[:350],
        "content_type":row["content_type"],"url":_safe_url(row["source_url"]),
        "space_ids":row["space_ids"],"searchable":row["searchable"],**_source_state(row)} for row in rows[:limit]],
        "spaces":[{"space_id":space_id,"name":name} for space_id,name in params["spaces_by_id"].items()]}
    if len(rows)>limit:
        result["next_offset"]=offset+limit
    return result


def _related_chunks(conn,scoped,params,anchor,missing_spaces):
    # Look for a second Space using a lexical hit as context. A candidate
    # must still resemble the original query and share two additional terms.
    return conn.execute(scoped+""", anchor_terms AS (
        SELECT term FROM filtered f
        JOIN content_chunks c ON (c.owner_id,c.id)=(f.owner_id,f.chunk_id)
        CROSS JOIN LATERAL unnest(tsvector_to_array(to_tsvector('english',left(c.content,%(passage_chars)s)))) AS words(term)
        WHERE f.chunk_id=%(anchor)s AND length(term)>=4
          AND NOT term=ANY(tsvector_to_array(to_tsvector('english',%(query)s)))
    ), scored AS (
        SELECT m.chunk_id,target.space_id,
            e.embedding OPERATOR(public.<=>) %(vector)s::vector AS distance,
            (SELECT count(*) FROM anchor_terms
             WHERE term=ANY(tsvector_to_array(to_tsvector('english',left(c.content,%(passage_chars)s))))) AS shared_terms
        FROM matches m
        JOIN content_chunks c ON (c.owner_id,c.id)=(m.owner_id,m.chunk_id)
        JOIN chunk_embeddings e ON (e.owner_id,e.chunk_id)=(m.owner_id,m.chunk_id)
        CROSS JOIN LATERAL unnest(m.space_ids) AS target(space_id)
        WHERE c.kind='child' AND target.space_id=ANY(%(missing_spaces)s::uuid[])
          AND (e.provider,e.model,e.dimensions,e.embedding_version)=(%(provider)s,%(model)s,%(dimensions)s,%(version)s)
    ), best AS (
        SELECT DISTINCT ON (space_id) chunk_id,distance,shared_terms
        FROM scored WHERE shared_terms>=2 AND distance<=1-%(related_threshold)s
        ORDER BY space_id,shared_terms DESC,distance,chunk_id
    )
    SELECT chunk_id FROM best ORDER BY shared_terms DESC,distance,chunk_id LIMIT %(candidates)s
    """,{**params,"anchor":anchor,"missing_spaces":missing_spaces,
         "related_threshold":params.get("related_threshold",_MCP_RELATED_SOURCE_THRESHOLD)}).fetchall()


def _search(conn,params,request,settings,config):
    spaces_by_id=params.get("spaces_by_id")
    response={"status":"no_evidence","evidence":[],"coverage":{"sources":0,"spaces_requested":len(params["spaces"])},
              "retrieval_mode":"semantic" if request.search_mode=="semantic" else "lexical"}
    if spaces_by_id is not None:
        response["coverage"]["by_space"]=[
            {"space_id":space_id,"name":name,"sources":0} for space_id,name in spaces_by_id.items()
        ]
    if not params["spaces"]:
        return response
    rerank_enabled=settings is not None and settings.retrieval_rerank_enabled
    # Check for candidates before sending the user's query to the provider.
    params.update(query=request.query,kind=request.source_type,content_type=request.content_type,
                  item=request.item_id,url=request.source_url,date_from=request.date_from,date_to=request.date_to,
                  candidates=config.candidate_limit,passage_chars=config.passage_chars)
    filters=f"""
      (%(kind)s::text IS NULL OR x.extraction_type=%(kind)s)
      AND (%(content_type)s::text IS NULL OR i.content_type=%(content_type)s)
      AND (%(item)s::uuid IS NULL OR s.item_id=%(item)s)
      AND (%(url)s::text IS NULL OR {_URL}=%(url)s OR c.source_locator->>'post_url'=%(url)s)
    """
    # Prefer publication date. Epoch values from social sources and ISO dates
    # become sortable dates. Undated results use the saved item's date.
    date_sql=f"""CROSS JOIN LATERAL (SELECT CASE
      WHEN {_PUBLISHED} ~ '^[0-9]{{10}}$' THEN (to_timestamp(({_PUBLISHED})::double precision) AT TIME ZONE 'UTC')::date
      WHEN left({_PUBLISHED},10) ~ '^[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}$'
        THEN CASE WHEN pg_input_is_valid(left({_PUBLISHED},10),'date') THEN left({_PUBLISHED},10)::date ELSE i.created_at::date END
      ELSE i.created_at::date END AS evidence_date) dates"""
    scoped=f"""WITH scope AS ({_SCOPE}), matches AS MATERIALIZED (
      SELECT DISTINCT s.chunk_id,s.owner_id,s.item_id,s.chunk_set_id,s.space_ids FROM scope s {_SOURCE} {date_sql} WHERE {filters}
      AND (%(date_from)s::date IS NULL OR dates.evidence_date >= %(date_from)s::date)
      AND (%(date_to)s::date IS NULL OR dates.evidence_date <= %(date_to)s::date)
    ), filtered AS (SELECT DISTINCT chunk_id,owner_id FROM matches)"""
    candidates=conn.execute(scoped+""", terms AS (
       SELECT websearch_to_tsquery('simple',%(query)s) exact,
              to_tsquery('simple',string_agg(quote_literal(term),' | ')) broad,
              array_agg(term) AS keywords
       FROM unnest(tsvector_to_array(to_tsvector('english',%(query)s))) AS t(term)
       WHERE term NOT IN ('compar','differ','explain','discuss','summar','tell','evid','sourc','report','relat')
    ), lexical_candidates AS (
    SELECT f.chunk_id,to_tsvector('simple',c.content) @@ t.exact AS exact_match,
        coalesce(ts_rank_cd(to_tsvector('simple',c.content),t.exact),0)*3
        +coalesce(ts_rank_cd(to_tsvector('english',c.content),t.broad),0) AS score
    FROM filtered f JOIN content_chunks c ON (c.owner_id,c.id)=(f.owner_id,f.chunk_id)
    CROSS JOIN terms t
    CROSS JOIN LATERAL (SELECT count(*) AS matched FROM unnest(t.keywords) AS k(term)
      WHERE k.term=ANY(tsvector_to_array(to_tsvector('english',c.content)))) overlap
    WHERE c.kind='child' AND (to_tsvector('simple',c.content) @@ t.exact
      OR (to_tsvector('english',c.content) @@ t.broad
          AND overlap.matched >= greatest(least(2,cardinality(t.keywords)),
              ceil(cardinality(t.keywords)*0.6))))
    ORDER BY score DESC,f.chunk_id
    LIMIT %(candidates)s)
    SELECT EXISTS(SELECT 1 FROM filtered) AS has_candidates,
        ARRAY(SELECT chunk_id FROM lexical_candidates ORDER BY score DESC,chunk_id) AS lexical_ids,
        ARRAY(SELECT chunk_id FROM lexical_candidates WHERE exact_match) AS lexical_exact_ids""",params).fetchone()
    if not candidates["has_candidates"]:
        return response
    lexical=[{"chunk_id":chunk_id} for chunk_id in candidates["lexical_ids"]] if request.search_mode=="hybrid" else []
    embedding=EmbeddingConfig.from_settings(settings)
    vector=_query_vector(request.query,settings,embedding)
    if request.search_mode=="semantic":
        response["retrieval_mode"]="semantic"
        if vector is None:
            response["status"]="unavailable"
            return response
    semantic=[]
    weaker_semantic=[]
    if vector is not None:
        if request.search_mode=="hybrid":
            response["retrieval_mode"]="hybrid"
        minimum_similarity = config.semantic_threshold
        if spaces_by_id is not None and not lexical:
            minimum_similarity = min(minimum_similarity,_MCP_SEMANTIC_FALLBACK_THRESHOLD)
        params.update(provider=embedding.provider,model=embedding.model,dimensions=embedding.dimensions,
                      version=embedding.version,vector=_format_vector(vector),threshold=config.semantic_threshold,
                      minimum_similarity=minimum_similarity)
        matches=conn.execute(scoped+""", compatible AS MATERIALIZED (
           SELECT f.chunk_id,e.embedding,c.content FROM filtered f
           JOIN chunk_embeddings e ON (e.owner_id,e.chunk_id)=(f.owner_id,f.chunk_id)
           JOIN content_chunks c ON (c.owner_id,c.id)=(f.owner_id,f.chunk_id)
           WHERE (e.provider,e.model,e.dimensions,e.embedding_version)=
                 (%(provider)s,%(model)s,%(dimensions)s,%(version)s)
        ), ranked AS (
           SELECT chunk_id,embedding OPERATOR(public.<=>) %(vector)s::vector AS distance,
              (SELECT count(*) FROM unnest(tsvector_to_array(to_tsvector('english',%(query)s))) AS t(term)
               WHERE term=ANY(tsvector_to_array(to_tsvector('english',content)))) AS shared_terms
           FROM compatible
        )
        SELECT chunk_id,distance<=1-%(threshold)s AS meets_threshold,distance,shared_terms
        FROM ranked WHERE distance<=1-%(minimum_similarity)s ORDER BY distance,chunk_id
        LIMIT %(candidates)s""",params).fetchall()
        semantic=[row for row in matches if row["meets_threshold"]]
        if not lexical and not semantic and minimum_similarity < config.semantic_threshold:
            # Below the normal confidence threshold, only return a small
            # set of leads. A modest overlap bonus helps distinguish near-tied
            # semantic matches without requiring keyword overlap.
            weaker_semantic=sorted(matches,key=lambda row:(
                row["distance"]-0.02*min(row["shared_terms"],2),str(row["chunk_id"])
            )) if request.search_mode=="hybrid" else matches
            if not rerank_enabled:
                weaker_semantic=weaker_semantic[:_MCP_WEAK_SEMANTIC_LIMIT]
            if weaker_semantic:
                response["retrieval_mode"]="semantic_fallback"
    order,signals=_rank(lexical,semantic or weaker_semantic,config)
    if weaker_semantic:
        signals={chunk:["semantic_fallback"] for chunk in order}
    if not order:
        return response
    def fetch_evidence(chunks):
        return conn.execute(scoped+f" SELECT s.space_ids,{_META} FROM matches s {_SOURCE} "
                            "WHERE s.chunk_id=ANY(%(chunks)s::uuid[]) ORDER BY s.item_id DESC",
                            {**params,"chunks":chunks}).fetchall()

    rows=fetch_evidence(order)
    if spaces_by_id is not None and vector is not None and lexical and request.limit>1:
        covered={space_id for row in rows for space_id in row["space_ids"]}
        missing_spaces=[space_id for space_id in spaces_by_id if space_id not in covered]
        if covered and missing_spaces:
            if rerank_enabled:
                params["related_threshold"]=_MCP_RERANK_RELATED_SOURCE_THRESHOLD
            related=_related_chunks(conn,scoped,params,lexical[0]["chunk_id"],missing_spaces)
            new_chunks=list(dict.fromkeys(row["chunk_id"] for row in related if row["chunk_id"] not in signals))
            if new_chunks:
                rows.extend(fetch_evidence(new_chunks))
                order.extend(new_chunks)
                signals.update({chunk:["related_source"] for chunk in new_chunks})
    by_id={row["chunk_id"]:row for row in rows}
    rerank_scores=None
    if rerank_enabled:
        rerank_scores=_rerank(request.query,order,by_id,settings)
        response["reranker"]={"model":settings.retrieval_rerank_model,
                              "status":"unavailable" if rerank_scores is None else "completed"}
        if rerank_scores is not None:
            exact_ids=set(candidates.get("lexical_exact_ids",[])) if request.search_mode=="hybrid" else set()
            order=sorted((chunk for chunk,score in rerank_scores.items()
                          if score>=settings.retrieval_rerank_threshold or chunk in exact_ids),
                         key=lambda chunk:(-rerank_scores[chunk],str(chunk)))
        elif weaker_semantic:
            order=order[:_MCP_WEAK_SEMANTIC_LIMIT]
    seen_hashes,seen_sources,primary,overflow=set(),set(),[],[]
    for chunk in order:
        row=by_id.get(chunk)
        if not row or row["content_sha256"] in seen_hashes:
            continue
        seen_hashes.add(row["content_sha256"])
        (overflow if row["item_id"] in seen_sources else primary).append(row)
        seen_sources.add(row["item_id"])
    preferred=[]
    if spaces_by_id is not None:
        represented=set()
        for row in primary:
            if represented.issuperset(row["space_ids"]):
                continue
            represented.update(row["space_ids"])
            preferred.append(row)
    preferred_ids={row["chunk_id"] for row in preferred}
    budget=config.response_chars
    sources_by_space={}
    for row in preferred+[row for row in primary if row["chunk_id"] not in preferred_ids]+overflow:
        if budget<=0 or len(response["evidence"])>=request.limit:
            break
        evidence=_evidence(row)
        evidence["passage_truncated"] |= len(evidence["passage"])>budget
        evidence["passage"]=evidence["passage"][:budget]
        evidence["match_signals"]=signals[row["chunk_id"]]
        if rerank_scores is not None:
            evidence["rerank_score"]=rerank_scores[row["chunk_id"]]
        if spaces_by_id is not None:
            evidence["space_ids"]=row["space_ids"]
            for space_id in row["space_ids"]:
                sources_by_space.setdefault(space_id,set()).add(row["item_id"])
        budget-=len(evidence["passage"])
        response["evidence"].append(evidence)
    if response["evidence"]:
        response["status"]="ok"
        response["coverage"]["sources"]=len({entry["item_id"] for entry in response["evidence"]})
    for entry in response["coverage"].get("by_space",[]):
        entry["sources"]=len(sources_by_space.get(entry["space_id"],()))
    return response


def expand(conn,user_id,space_ids,evidence_id,config,mode="parent"):
    params=_scope(conn,user_id,space_ids)
    params.update(chunk=evidence_id,budget=config.expansion_chars)
    row=conn.execute(f"""WITH scope AS ({_SCOPE}), target AS (
      SELECT s.owner_id,c.id,c.parent_chunk_id,c.chunk_set_id,c.ordinal
      FROM scope s JOIN content_chunks c ON (c.owner_id,c.id)=(s.owner_id,s.chunk_id)
      WHERE s.chunk_id=%(chunk)s
    )
    SELECT t.id,left(p.content,%(budget)s) AS context,char_length(p.content)>%(budget)s AS truncated
      FROM target t JOIN content_chunks p ON (p.owner_id,p.chunk_set_id,p.id)=
        (t.owner_id,t.chunk_set_id,coalesce(t.parent_chunk_id,t.id))""",params).fetchone()
    if not row:
        raise NotFoundError("Evidence is unavailable in the selected Spaces")
    if mode=="parent":
        return {"evidence_id":evidence_id,"context":row["context"],"truncated":row["truncated"]}
    adjacent=conn.execute(f"""WITH scope AS ({_SCOPE}), target AS (
        SELECT s.owner_id,c.chunk_set_id,c.ordinal,c.parent_chunk_id,c.source_locator
        FROM scope s JOIN content_chunks c ON (c.owner_id,c.id)=(s.owner_id,s.chunk_id)
        WHERE s.chunk_id=%(chunk)s)
      SELECT c.id,left(c.content,%(budget)s/2) AS passage,
        char_length(c.content)>%(budget)s/2 AS truncated
      FROM target t JOIN content_chunks c ON (c.owner_id,c.chunk_set_id)=(t.owner_id,t.chunk_set_id)
      WHERE c.kind='child' AND c.ordinal BETWEEN t.ordinal-1 AND t.ordinal+1 AND c.ordinal<>t.ordinal
        AND c.parent_chunk_id IS NOT DISTINCT FROM t.parent_chunk_id
        AND c.source_locator->>'post_id' IS NOT DISTINCT FROM t.source_locator->>'post_id'
        AND c.source_locator->>'page' IS NOT DISTINCT FROM t.source_locator->>'page'
        AND c.source_locator->'headings' IS NOT DISTINCT FROM t.source_locator->'headings'
        ORDER BY c.ordinal""",params).fetchall()
    return {"evidence_id":evidence_id,"neighbors":adjacent}


def source_details(conn,user_id,space_ids,item_id):
    params=_scope(conn,user_id,space_ids)
    params.update(item=item_id,passage_chars=1)
    row=conn.execute(f"""WITH scope AS ({_SCOPE}) SELECT {_META}
      FROM scope s {_SOURCE} WHERE s.item_id=%(item)s ORDER BY c.ordinal,s.chunk_id LIMIT 1""",params).fetchone()
    if not row:
        raise NotFoundError("Source is unavailable in the selected Spaces")
    details=_evidence(row)
    return {key:details[key] for key in ("item_id","content_version_id","extracted_item_id","source","provenance","extraction_status",
                                       "missing_metadata")}


def read_space_source(conn,user_id,space_id,item_id,offset,config):
    """Read the indexed content of a known source without relevance filtering."""
    params=_scope(conn,user_id,[space_id])
    params.update(item=item_id,offset=offset,budget=config.response_chars)
    if not conn.execute("""SELECT 1 FROM spaces s JOIN space_saved_items m
      ON (m.owner_id,m.space_id)=(s.owner_id,s.id) JOIN saved_items i ON (i.owner_id,i.id)=(m.owner_id,m.item_id)
      WHERE s.id=ANY(%(spaces)s::uuid[]) AND s.user_id=%(user)s
        AND i.id=%(item)s AND i.user_id=%(user)s""",params).fetchone():
        raise NotFoundError("Source is unavailable in the selected Space")
    row=conn.execute(f"""WITH scope AS ({_SCOPE}), blocks AS (
      SELECT DISTINCT p.id,p.ordinal,p.content,p.chunk_set_id
      FROM scope s JOIN content_chunks c ON (c.owner_id,c.id)=(s.owner_id,s.chunk_id)
      JOIN content_chunks p ON (p.owner_id,p.chunk_set_id,p.id)=
        (c.owner_id,c.chunk_set_id,coalesce(c.parent_chunk_id,c.id))
      WHERE s.item_id=%(item)s
    ), body AS (
      SELECT string_agg(content,E'\\n\\n' ORDER BY ordinal,id) AS content FROM blocks
    ) SELECT substring(content FROM %(offset)s+1 FOR %(budget)s) AS text,
      char_length(content) AS total_chars FROM body""",params).fetchone()
    if not row or row["total_chars"] is None:
        return {"status":"no_evidence","item_id":item_id,"space_id":space_id,"text":"","total_chars":0}
    details=source_details(conn,user_id,[space_id],item_id)
    response={"status":"ok","space_id":space_id,**details,"text":row["text"],"total_chars":row["total_chars"],"offset":offset}
    end=offset+len(row["text"])
    if end<row["total_chars"]:
        response["next_offset"]=end
    return response
