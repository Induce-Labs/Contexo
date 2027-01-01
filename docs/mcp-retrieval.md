# Contexo knowledge MCP

The read-only MCP server mounts at `/knowledge/mcp` in the Contexo
FastAPI process. Mounting lets both surfaces use the same database pool,
principal mapping, and retrieval services. Streamable HTTP is stateless
and JSON responses are bounded. There is no separate database access
surface or MCP worker.

## Deployment

Apply migration 061 and install the pinned FastMCP 4.2.10 dependency.
Set `MCP_ENABLED=true`, `RLS_ENABLED=true`, and the existing restricted
`DATABASE_API_URL`. Local development uses
`http://127.0.0.1:8000/knowledge/mcp` and the same token checks.
For remote access, terminate TLS at the API ingress, preserve the
configured Host header, and set `MCP_PUBLIC_URL` to the full HTTPS
endpoint ending in `/knowledge/mcp`. Other Hosts and unapproved browser
origins are rejected. `/knowledge/health` checks the process and
`/knowledge/ready` checks the restricted token lookup against PostgreSQL.

Clients authenticate by sending a Contexo bearer token in the HTTP
`Authorization` header. Use an MCP client that supports a custom HTTP
header. This transport does not advertise OAuth discovery or implement
interactive sign-in, so an OAuth-only connector requires a future
integration. Local desktop development can use the same HTTP transport
on loopback; there is no unauthenticated stdio mode.

## Token lifecycle

Send the ordinary Neon Auth session bearer to
`POST /api/v1/mcp-tokens` with a label and the chosen Space IDs.
`lifetime_minutes` defaults to 60 and accepts 1 through 1,440.
The endpoint returns the MCP secret once. Save it in the client's
credential store and configure `Authorization: Bearer <token>`. Do not
place the token in project configuration or logs.

`GET /api/v1/mcp-tokens` lists metadata from the caller's own tokens.
`DELETE /api/v1/mcp-tokens/{id}` revokes one. PostgreSQL stores the
SHA-256 digest and the allowed Space IDs. The restricted verifier maps
the digest to the internal app-user principal and rechecks expiry and
revocation on each HTTP request. The tool layer validates the token's
Space grant, and the canonical retrieval service independently checks
live Space ownership and membership before returning evidence.

## Tool selection

| Task | Tool | Expected call |
| --- | --- | --- |
| Find an exact Space named Research | `list_spaces` | No arguments. If two names match, ask which one. |
| Find or compare facts in selected Spaces | `search_space_knowledge` | Supply the natural-language query and 1–10 exact Space IDs. Optionally set source, content, date, or item filters and a 1–20 passage limit. Cite the URLs and locators in the results. |
| Read the section containing a hit | `get_evidence_context` | Supply the returned evidence ID, the same Space scope and `mode=parent` or `mode=neighbors`. |
| Check an item's publication date or file reference | `get_source_details` | Supply the returned saved-item ID and the same Space scope. |

The initial search contains excerpts and citation information, with
flags for unavailable metadata and truncation. When it returns
`no_evidence`, report the evidence gap. Request more context only if the
excerpt is insufficient, and request source details only when the
existing citation fields do not answer the question.

## Verification

FastMCP is pinned to 4.2.10 in both Python dependency manifests.
Migration 061 was applied and verified on the disposable Neon branch.
The authenticated HTTP test exercises the mounted server with a real
FastMCP client, the restricted API database login, signed synthetic Neon
Auth sessions, token expiration and revocation, cross-owner denial, and
tool argument limits. The API regression suite passed 184 tests.

The live synthetic evidence evaluation used OpenRouter's GPT-5.4 mini and
Claude Sonnet 4.6. Each passed six of seven scenarios on its full run,
with zero wrong-tool, unnecessary or invalid calls and four of four
expected citations. Targeted retests of the remaining comparison and
source-detail scenarios passed after the evaluator accepted equivalent
duration and date formatting. Every scenario passed across the runs.
The reproducible harness is `apps/api/scripts/verify_phase7_mcp.py`.

Public hosting and native OAuth-only connectors have not been verified.
The tested client uses a manually provisioned, Space-scoped bearer token.

## What is eligible for retrieval

Content is returned only for members of a granted Collection whose selected extraction result has a `completed` indexing job. Saved items in no Collection, and items only inside a folder linked to a Collection, are not visible.

`list_space_sources` also lists members that are not indexed, with their title, type and URL and `searchable: false`. Partial extraction results are indexed and returned, marked `partially_extracted`. A Collection showing a failed refresh can still serve its earlier indexed result.
