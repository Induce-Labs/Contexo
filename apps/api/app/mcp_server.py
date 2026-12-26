"""Read-only FastMCP adapter for Contexo's canonical retrieval service."""
from contextlib import contextmanager
from datetime import date
import logging
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID
import jwt

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.auth import AccessToken, RemoteAuthProvider, TokenVerifier, require_scopes
from fastmcp.server.dependencies import get_access_token
from mcp.types import ToolAnnotations
import psycopg
from pydantic import Field
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from app.core.config import get_settings
from app.core.auth import _public_key_for_token
from app.core.db import get_connection, reset_auth_subject, set_auth_subject
from app.core.errors import AppError
from app.core.logging import get_logger
from app.services import mcp_oauth_grants, mcp_tokens, retrieval

logger=get_logger(__name__)
_SPACE_IDS=Annotated[list[UUID],Field(min_length=1,max_length=10,
    description="Exact Space IDs from list_spaces or prior context. Ask the user if names are ambiguous.")]


class ContexoTokenVerifier(TokenVerifier):
    async def verify_token(self,token: str) -> AccessToken | None:
        settings = get_settings()
        if settings.mcp_oauth_enabled and not token.startswith("ctx_mcp_"):
            return await run_in_threadpool(_verify_oauth_token, token, settings)
        try:
            record=await run_in_threadpool(mcp_tokens.resolve,token)
        except (AppError,psycopg.Error) as exc:
            logger.warning("mcp_token_store_unavailable",error_type=type(exc).__name__)
            return None
        if not record:
            return None
        if settings.is_staging and record["subject"] not in settings.staging_subjects and not settings.hosted_new_accounts:
            return None
        return AccessToken(token=token,client_id=str(record["token_id"]),subject=record["subject"],
                           scopes=[mcp_tokens.SCOPE],expires_at=int(record["expires_at"].timestamp()),
                           claims={"space_ids":[str(space) for space in record["space_ids"]]})


def _verify_oauth_token(token: str, settings) -> AccessToken | None:
    try:
        claims = jwt.decode(token, _public_key_for_token(token), algorithms=["EdDSA"],
                            issuer=settings.neon_auth_base_url.rstrip("/"), audience=settings.mcp_public_url,
                            options={"require": ["iss", "aud", "exp", "sub"]})
        subject = claims["sub"]
        client_id = claims.get("client_id") or claims.get("azp")
        if not isinstance(subject,str) or not subject or not isinstance(client_id,str) or not client_id:
            return None
        if claims.get("client_id") and claims.get("azp") and claims["client_id"] != claims["azp"]:
            return None
        if settings.is_staging and not settings.permits_staging_subject(subject) and not getattr(settings,"hosted_new_accounts",False):
            return None
        allowed = mcp_oauth_grants.resolve(subject,client_id)
        if allowed is None:
            return None
        return AccessToken(token=token,client_id=client_id,subject=subject,scopes=[mcp_tokens.SCOPE],
                           expires_at=int(claims["exp"]),claims={"space_ids":[str(space) for space in allowed]})
    except (jwt.PyJWTError,AppError,psycopg.Error,ValueError,TypeError):
        return None


@contextmanager
def _request(operation, requested_spaces=None):
    identity=get_access_token()
    if identity is None or not identity.subject or mcp_tokens.SCOPE not in identity.scopes:
        raise ToolError("Authentication required")
    allowed={UUID(value) for value in identity.claims["space_ids"]}
    if requested_spaces is not None and not set(requested_spaces)<=allowed:
        raise ToolError("One or more Spaces are unavailable")
    context=set_auth_subject(identity.subject)
    try:
        with get_connection() as conn:
            yield conn,identity.subject,sorted(allowed)
        logger.info("mcp_tool_completed",operation=operation,space_count=len(allowed if requested_spaces is None else requested_spaces))
    except AppError as exc:
        logger.info("mcp_tool_rejected",operation=operation,code=exc.code)
        raise ToolError("One or more requested resources are unavailable") from None
    except psycopg.Error as exc:
        logger.warning("mcp_tool_database_error",operation=operation,error_type=type(exc).__name__)
        raise ToolError("Knowledge service is temporarily unavailable. Retry later.") from None
    finally:
        reset_auth_subject(context)


def create_mcp_app(settings):
    if not settings.rls_enabled or not settings.database_api_url:
        raise RuntimeError("MCP requires RLS_ENABLED and DATABASE_API_URL")
    public_url=(settings.mcp_public_url or "").strip() or None
    parsed=urlsplit(public_url) if public_url else None
    if parsed and (parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password
                   or parsed.query or parsed.fragment or parsed.path!="/knowledge/mcp"):
        raise ValueError("MCP_PUBLIC_URL must be an HTTPS URL ending in /knowledge/mcp")
    # Keep protocol argument dumps out of normal API logs, including in debug.
    logging.getLogger("fastmcp").setLevel(logging.WARNING)
    logging.getLogger("mcp").setLevel(logging.WARNING)
    base_url=public_url.removesuffix("/mcp") if public_url else None
    verifier=ContexoTokenVerifier(base_url=base_url,required_scopes=[mcp_tokens.SCOPE])
    auth_provider=verifier
    if getattr(settings,"mcp_oauth_enabled",False):
        if not public_url or not settings.neon_auth_base_url:
            raise RuntimeError("MCP OAuth requires the public resource URL and Neon Auth issuer")
        auth_provider=RemoteAuthProvider(token_verifier=verifier,base_url=base_url,
            authorization_servers=[settings.neon_auth_base_url.rstrip("/")],
            scopes_supported=["openid","profile","email","offline_access"],challenge_scopes=["openid"],
            required_scopes=[mcp_tokens.SCOPE],resource_name="Contexo Knowledge")
    server=FastMCP("Contexo Knowledge",mask_error_details=True,strict_input_validation=True,
        instructions=("For general questions about saved content, call search_space_knowledge directly with the query. "
                      "Omit space_ids to search all authorized Spaces automatically. No Space selection or confirmation is needed. "
                      "Use list_spaces only to enumerate Spaces or resolve an explicitly named Space; clarify only an ambiguous explicit name. "
                      "For requests to list, show, count, or inventory the saved items or sources in one or more Spaces, use list_space_sources. "
                      "It enumerates saved membership including sources that have no searchable text; continue through every next_offset before calling an inventory complete. "
                      "When asked to read, summarize or explain one named saved item, find its item ID with list_space_sources and call read_space_source directly. "
                      "Read further pages using next_offset as needed. Do not use topic relevance search as a substitute for reading the selected item. "
                      "Search for the content being requested. Leave out formatting and citation instructions. "
                      "If a conversational query returns no_evidence, retry once with likely source terms "
                      "(for example, use 'registration deadline' for 'last day to sign up'). "
                      "For a multi-part question, search missing facts with focused queries. "
                      "When asked for each source or Space, use coverage.by_space and each passage's space_ids "
                      "to account for all relevant results. Space names are labels; authorization was already checked. "
                      "Review semantic_fallback and related_source passages for relevance before citing. "
                      "Report unsupported facts."),
        auth=auth_provider)
    tool_options={"auth":require_scopes(mcp_tokens.SCOPE),
                  "annotations":ToolAnnotations(readOnlyHint=True,destructiveHint=False,openWorldHint=False)}

    @server.tool(**tool_options)
    def list_spaces(offset: Annotated[int,Field(ge=0,le=2147483647)]=0) -> dict:
        """List authorized Spaces or resolve a Space the user explicitly named.

        General questions about saved content should go directly to
        search_space_knowledge without space_ids, which searches all authorized
        Spaces. Space names need not match the question topic. Use this list
        for discovery, never as evidence for a factual answer. Clarify a Space
        only if the user explicitly named it and its identity is ambiguous.
        Returns up to 50 IDs and names. Continue with next_offset if present.
        """
        with _request("list_spaces") as (conn,user,allowed):
            rows=conn.execute("""SELECT id,name FROM spaces
                WHERE user_id=%s AND id=ANY(%s::uuid[]) ORDER BY lower(name),id LIMIT 51 OFFSET %s""",
                (user,allowed,offset)).fetchall()
            result = {"status":"ok","spaces":[{"space_id":row["id"],"name":row["name"][:200]} for row in rows[:50]],
                "default_search_scope":"all_authorized_spaces",
                "search_guidance":"For general questions, call search_space_knowledge with the query and omit space_ids. "
                    "No Space selection is needed. Space names are labels and do not limit which topics their content covers. "
                    "For a complete list of saved items, use list_space_sources. "
                    "Ask for clarification only if the user explicitly names an ambiguous Space."}
            if len(rows) > 50:
                result["next_offset"] = offset + 50
            return result

    @server.tool(**tool_options)
    def list_space_sources(
        space_ids: Annotated[list[UUID] | None,Field(min_length=1,max_length=10,
            description="Optional Space IDs; omit to list sources in all authorized Spaces.")]=None,
        limit: Annotated[int,Field(ge=1,le=50)]=50,
        offset: Annotated[int,Field(ge=0,le=2147483647)]=0,
    ) -> dict:
        """List saved items, files, links, images and documents in authorized Spaces.

        Use this for inventory or when asked what a user has saved in a Space,
        including sources with no searchable extraction. The response lists
        item IDs, titles, content types, Space IDs and searchable status.
        Omit space_ids to list all authorized Spaces. Follow next_offset to
        complete the inventory. Use search_space_knowledge for factual queries.
        """
        with _request("list_space_sources",space_ids) as (conn,user,allowed):
            return retrieval.list_space_sources(conn,user,allowed if space_ids is None else space_ids,limit,offset)

    @server.tool(**tool_options)
    def read_space_source(
        space_id: Annotated[UUID,Field(description="Authorized Space containing the saved item.")],
        item_id: Annotated[UUID,Field(description="Saved item ID obtained from list_space_sources or search_space_knowledge.")],
        offset: Annotated[int,Field(ge=0,le=2147483647)]=0,
    ) -> dict:
        """Read or summarize the extracted text of a specific saved item.

        Use after locating the item by its title in list_space_sources.
        Reads ordered indexed content directly without a search query or
        relevance cutoff. Continue with next_offset for remaining content.
        Includes source metadata and provenance. Images expose OCR text only.
        """
        with _request("read_space_source",[space_id]) as (conn,user,_):
            return retrieval.read_space_source(conn,user,space_id,item_id,offset,
                                               retrieval.RetrievalConfig.from_settings(settings))

    @server.tool(**tool_options)
    def search_space_knowledge(
        query: Annotated[str,Field(min_length=1,max_length=2000,description="Natural-language question or an exact identifier.")],
        space_ids: Annotated[list[UUID] | None,Field(min_length=1,max_length=10,
            description="Optional narrowing filter. Omit or pass null to automatically search every authorized Space. Use only for a Space the user explicitly chose.")]=None,
        limit: Annotated[int,Field(ge=1,le=20,description="Maximum passages. Use a small limit unless breadth is needed.")]=6,
        source_type: Literal["webpage","document","image","text","social_post","social_profile"] | None=None,
        content_type: Literal["link","pdf","file","image","text"] | None=None,
        item_id: UUID | None=None,
        source_url: Annotated[str,Field(max_length=2048)] | None=None,
        date_from: date | None=None,
        date_to: date | None=None,
        search_mode: Literal["hybrid","semantic"]="hybrid",
    ) -> dict:
        """Answer questions about saved content by searching all authorized Spaces by default.

        Call directly with a natural-language question. No prior list_spaces
        call or Space selection is necessary. Omit space_ids for general
        questions; the connected account already authorized the search scope.
        Use exact IDs only when a user explicitly asks to narrow the search.
        Supports keyword and semantic search, exact lookups, and comparisons
        across sources. For a complete inventory of saved items or files, use
        list_space_sources instead. For more text around a known evidence ID, use
        get_evidence_context instead.
        Each hit includes the passage, Space IDs, citation metadata, item ID and
        evidence ID. Coverage lists the Spaces searched and how many sources
        were returned from each.
        A search can return zero or more relevant hits, regardless of how many
        Spaces were searched. For missing parts of a multi-part question, search
        for those facts separately. Preserve conflicting claims.
        Date bounds are inclusive. Optional filters narrow the candidate set.
        Set search_mode to semantic when the user explicitly wants a
        meaning-only search. Hybrid search is the default.
        """
        with _request("search_space_knowledge",space_ids) as (conn,user,allowed):
            try:
                request=retrieval.SearchQuery(query=query,limit=limit,source_type=source_type,
                    content_type=content_type,item_id=item_id,source_url=source_url,date_from=date_from,date_to=date_to,
                    search_mode=search_mode)
            except ValueError:
                raise ToolError("Provide a non-empty query and an ordered date range") from None
            config=retrieval.RetrievalConfig.from_settings(settings)
            scope = allowed if space_ids is None else space_ids
            return retrieval.search_granted_spaces(conn,user,scope,request,settings,config)

    @server.tool(**tool_options)
    def get_evidence_context(
        evidence_id: Annotated[UUID,Field(description="Stable evidence ID returned by search.")],
        space_ids: _SPACE_IDS,
        mode: Literal["parent","neighbors"]="parent",
    ) -> dict:
        """Expand a known passage within the same authorized Spaces as the search.

        Use parent for the containing section and neighbors for adjacent
        passages. This is bounded context, not a new search or a full document.
        Truncation is flagged when text exceeds its budget.
        """
        with _request("get_evidence_context",space_ids) as (conn,user,_):
            return {"status":"ok",**retrieval.expand(conn,user,space_ids,evidence_id,
                    retrieval.RetrievalConfig.from_settings(settings),mode)}

    @server.tool(**tool_options)
    def get_source_details(
        item_id: Annotated[UUID,Field(description="Saved item ID from a search hit.")],
        space_ids: _SPACE_IDS,
    ) -> dict:
        """Fetch citation metadata for a known saved item in the selected authorized Spaces.

        Use for source details when the existing citation is insufficient. It
        returns title, original URL or file reference, provenance and available
        author/date, with missing fields flagged. It does not return a passage.
        """
        with _request("get_source_details",space_ids) as (conn,user,_):
            return {"status":"ok",**retrieval.source_details(conn,user,space_ids,item_id)}

    @server.custom_route("/health",methods=["GET"],include_in_schema=False)
    async def health(_):
        return JSONResponse({"status":"ok"})

    @server.custom_route("/ready",methods=["GET"],include_in_schema=False)
    async def ready(_):
        def check():
            with get_connection() as conn:
                conn.execute("SELECT * FROM public.resolve_mcp_token(NULL::bytea)").fetchall()
        try:
            await run_in_threadpool(check)
        except (psycopg.Error,AppError) as exc:
            logger.warning("mcp_readiness_failed",error_type=type(exc).__name__)
            return JSONResponse({"status":"unavailable"},status_code=503)
        return JSONResponse({"status":"ready"})

    local_hosts=["127.0.0.1","localhost","[::1]"]
    hosts=[parsed.netloc] if parsed else local_hosts+[host+":*" for host in local_hosts]
    origins=[f"https://{parsed.netloc}"] if parsed else ["http://"+host for host in hosts]
    return server.http_app(path="/mcp",transport="streamable-http",stateless_http=True,json_response=True,
                           host_origin_protection=True,allowed_hosts=hosts,allowed_origins=origins,
                           max_request_body_size=32768)
