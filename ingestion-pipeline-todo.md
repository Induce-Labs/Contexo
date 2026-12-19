# Contexo --- Ingestion Pipeline & MCP Retrieval TODO

## Objective

Build a reliable asynchronous ingestion pipeline that turns content
deliberately added to **Spaces** into structured, searchable knowledge.
The knowledge base must support accurate retrieval by frontier models
(GPT, Claude, Gemini, etc.) through an MCP server implemented with
**FastMCP (Python)**.

## Existing architecture

-   Frontend: Next.js
-   Backend: FastAPI
-   Database: Neon PostgreSQL
-   Authentication: Neon Auth with internal `app_users` identity mapping
-   Storage: Existing object storage
-   Background processing: Existing extraction job/worker architecture
-   Retrieval: PostgreSQL full-text search + vector search, with
    server-side ranking
-   MCP framework: **FastMCP for Python** --- https://gofastmcp.com/

**Execution rule:** Audit the repository and current schema first. Reuse
existing extraction, provenance, job, and ownership infrastructure. Do
not create duplicate systems or modify production.

------------------------------------------------------------------------

# 1. Product rules and ingestion boundary

## Collection --- lightweight capture only

-   [x] Save URLs, files, images, and text.
-   [x] Capture basic metadata: title, source, content type, timestamps,
    and lightweight source identifiers.
-   [x] Perform lightweight source detection and categorization.
-   [x] Do not run expensive scraping, OCR, transcription, full-text
    extraction, chunking, embedding, or indexing merely because an item
    exists in Collection.

## Spaces --- the only trigger for deep ingestion

-   [x] Trigger deep ingestion when an item is added to a Space.
-   [x] Check whether valid reusable extraction already exists before
    doing work.
-   [x] Reuse valid extraction, chunks, and embeddings where input and
    configuration versions match.
-   [x] Enqueue asynchronous processing only when required.
-   [x] Keep Space-specific status and enrichment separate from reusable
    content.
-   [x] Allow one item to belong to multiple Spaces.
-   [x] Removing an item from a Space must remove only that membership;
    it must not delete reusable extraction, chunks, or embeddings.
-   [x] Ensure retrieval is scoped to the Space(s) the user is
    authorized to search.

**Non-negotiable:** Collection is a lightweight capture and organization
layer. Deep ingestion happens only because an item is added to a Space.

Reverified against the disposable branch on 19 December 2026. URL and text
capture use the authenticated item API; upload format classification and
private object storage remain in the existing Collection upload operation.
Collection's bounded client-captured text excerpt and existing lightweight
search are retained. No deep extraction or derivation job is enqueued until
Space membership. The live end-to-end test below verifies reuse and retention
of extraction, chunk sets, embeddings and evidence IDs across Spaces.

------------------------------------------------------------------------

# 2. Phase 0 --- Repository, schema, and retrieval audit

-   [x] Map existing tables and relationships for saved items, Spaces,
    content versions, input manifests/objects, extraction identities,
    bindings, jobs, attempts, results, and Space-specific state.
-   [x] Identify existing services and workers that can be reused.
-   [x] Inspect object storage and upload flows.
-   [x] Inspect existing SSE status notifications and API response
    patterns.
-   [x] Identify current full-text, vector, pgvector, and embedding
    support.
-   [x] Identify existing provider integrations and credential handling.
-   [x] Trace how owner identity and Space membership are enforced in
    PostgreSQL.
-   [x] Inspect current FastAPI application structure and deployment
    model to determine the cleanest FastMCP integration.
-   [x] Review the relevant FastMCP documentation for server
    construction, tools, HTTP transport, authentication, authorization,
    and FastAPI/web-framework integration.
-   [x] Identify any existing MCP code or tool contracts; do not assume
    they exist.
-   [x] Identify missing components without proposing duplicate tables
    or services.
-   [x] Produce a proposed architecture, data-flow diagram, migration
    proposal, API contract, MCP tool contract, and test plan.

**Deliverable:** Audit and implementation proposal. No database changes
during this phase.

The schema map, ownership trace, gaps, proposed contracts, and test plan are in [ingestion-audit.md](docs/database/ingestion-audit.md). The existing API uses Neon Auth subjects and RLS to authorize Space membership. Provider acquisition uses AnyAPI and provider-specific connection services. The API and workers obtain credentials server-side, and the broker alone receives the scoped extraction storage credential. MCP token compatibility and isolated vector/retrieval verification passed in later phases, closing the Phase 0 audit exit criteria.

------------------------------------------------------------------------

# 3. Phase 1 --- Ingestion orchestration and reliability

## Pipeline stages

-   [x] Define explicit stage inputs and outputs. The following contracts describe the handoff between stages.
    -   [x] Source resolution takes an authorized Space membership and saved item and returns the owner, source, content version and extraction input binding.
    -   [x] Content acquisition takes the leased binding and manifest and returns input bytes verified against the expected size and SHA-256. For URL providers it also supplies the bound source URL.
    -   [x] Content extraction takes the verified input or bound URL and extractor version and returns text, structured provider output and evidence. URL-based AnyAPI evidence retains the provider_unverified designation.
    -   [x] Normalization takes an extraction result and normalization version and returns canonical text with a mapping back to the source result.
    -   [x] Chunking takes stored normalized text and a chunker configuration version and returns ordered text spans with offsets and parent result identity.
    -   [x] Embedding generation takes stored chunks and a model revision and returns a vector per chunk with model, dimension and input digest.
    -   [x] Persistence and indexing take versioned outputs and source identity and return committed artifact identifiers and indexing status scoped to the owner.
    -   [x] Completion and notification take the committed outcome and affected memberships and return an authorized Space status update through the existing SSE stream.
-   [x] Keep extraction, chunking, and embedding independently
    versioned.
-   [x] Make it possible to rechunk or re-embed stored extracted content
    without scraping or extracting the original source again.

## Jobs and failure handling

**Current status:** Disposable-branch migrations 039–052 and the separate dispatcher, processor, broker, and downstream worker entry points passed the scoped worker, broker, mixed-mode, cancellation, restricted-role, and automatic indexing integration checks documented below. The latest full API regression passed 138 tests. The browser observed a real scoped job reach Completed without a refresh. Scoped activation outside the disposable branch remains pending.

-   [x] Verify distinct PostgreSQL `session_user` values through Neon pooling using separate restricted processor logins.
-   [x] Provision isolated dispatcher and processor roles and implement scoped lease functions on a disposable development-derived branch.
-   [x] Build authenticated assignment delivery and a lease-scoped storage broker before switching extraction to restricted credentials.
-   [x] Verify cross-owner isolation, lease fencing and sync/import/webhook access with real restricted credentials.

**Identity verification (17 December 2026):** Temporary `milestone_dispatch` and `milestone_processor` logins on disposable branch `codex-dispatch-identity-verification` (parent `development`) retained their own `session_user` and `current_user` through pooled transactions, rollback, reconnect and concurrent use. Direct tenant/queue read and write denial checks passed. Neither login had queue claim permissions, so job-scoped and two-owner fixture tests remain open. Temporary roles were dropped and the branch was deleted. No changes were made to the running worker or development database.

**Scoped lease milestone — audit only:** Disposable development-derived branch `codex-scoped-lease-milestone` (`br-bitter-night-biok0v57`) was inspected and deleted. Development ledger ends at 038. Existing jobs and attempts store plaintext UUID lease tokens and require a compatible staged transition to hashed capabilities. Existing owner-owned SECURITY DEFINER trigger functions retain PUBLIC EXECUTE; trigger dependencies and effective risks require further review. No scoped functions, migration, synthetic owner fixtures or security tests were created. All dispatcher/processor and fencing acceptance criteria remain open.

**Scoped lease implementation started:** Additive migration `039_scoped_lease_prerequisites.sql` adds future generation, digest and processor-login fields with a constraint that keeps scoped assignments inactive. It was applied only to disposable branch `codex-scoped-lease-implementation` (`br-royal-king-bijb55ww`), parent development. The guard is validated and no scoped assignment exists. This does not implement mode separation or scoped functions. All security, two-owner, lifecycle and mixed-mode tests remain open. The existing worker continues unchanged; migration is not approved for development rollout.

**Mode fence started:** Migration `040_scoped_mode_fence.sql` adds a legacy-default mode and a constraint prohibiting scoped activation. Applied only to the existing disposable branch. The legacy worker query now selects only legacy jobs and treats a missing mode column as legacy for staged compatibility. All 47 existing branch jobs report legacy; scoped-mode behavior cannot yet be exercised because the guard prohibits activation. The API test suite reports 131 passed, 2 skipped; its connection-reuse fake was updated for RLS-enabled configuration. Scoped functions, roles, capability validation, two-owner and mixed-mode security checks are not implemented. Do not deploy these incomplete migrations.

-   [x] Reuse existing extraction jobs, attempts, results, and worker
    architecture.
-   [x] Trigger jobs from Space membership creation.
-   [x] Deduplicate equivalent jobs.
-   [x] Make each stage idempotent and safely retryable.
-   [x] Track stage, attempt, timestamps, and actionable error
    information.
-   [x] Support retries and lease recovery.
-   [x] Preserve the last successful result when a refresh fails.
-   [x] Handle cancellation and stale jobs safely.
-   [x] Prevent concurrent jobs from creating duplicate results.
-   [x] Ensure worker/API permissions follow existing restricted-role
    and RLS design.

**Reliability verification (disposable branch):** Migration 048 adds a unique active-job index per extraction identity. Two concurrent database connections attempting equivalent enqueue produced exactly one job; enqueue while it held a scoped lease produced no duplicate. A failed refresh left the prior successful-result head and identity pointer intact, and stale completion was denied. The refresh route coalesces active work and retains the previous processing mode. Real restricted API credentials verified that previously extracted text remained accessible during and after a failed refresh. Migration 049 validates failure codes and records them against the job and attempt, with retryable failures reported as queued. The restricted processor test verified an invalid code is rejected, while a valid storage failure records the expected error, stage and attempt completion timestamp. Existing restricted-login, two-owner, concurrent-claim, lease recovery, replay, and legacy-mode isolation tests passed again. Full API regression on the disposable branch: 133 passed, zero skipped or failed. Web TypeScript check passed. Browser refresh verification and real restricted sync/import/webhook verification remain open.

**Cancellation and independent derived stages (disposable branch):** Migration 050 cancels pending or running extraction after the final membership is removed, including Space deletion. Tests using restricted credentials verified that the first of two removals leaves the job active, concurrent final removals cancel the pending job once, and running scoped and legacy leases are revoked. Re-adding an item without a successful result creates fresh work; re-adding an item with a prior result reuses that result. Stale processors cannot update or finish cancelled jobs. A shared extraction identity remains active while another Space item requires it.

Migration 051 installs pgvector and adds owner-scoped chunk sets, chunks, and embeddings tied to immutable extraction results. The trusted maintenance entry point `python -m app.services.content_derivation` supports separate `rechunk` and `reembed` operations. Live OpenRouter verification with `openai/text-embedding-3-small` returned 1,536 dimensions. An invalid API key failed without committing an embedding; retry with the configured key succeeded. Repeating the same chunk/embedding configuration reused the artifacts, changing versions created independent artifacts, and the extraction job count did not change. Other owners could not read or derive the artifacts. This initial chunker uses bounded paragraph spans. Full source-specific normalization and hierarchical chunking remain in the later pipeline phases.

The actual restricted API and legacy worker connections also passed authenticated Google Drive webhook queue insertion and deduplication, sync claim and lease fencing, and Notion import job claim/cancellation with cross-owner denial. These tests exercised database permissions and application code with synthetic provider identifiers, without performing a live external provider import. The maintenance CLI was separately invoked using the restricted pooled API credential against a synthetic result; it returned the existing chunk set and added zero duplicate embeddings. The final full API regression suite with PostgreSQL tests enabled passed 138 tests, with zero skips or failures.

**Phase 1 automatic downstream verification:** Migration 052 transactionally enqueues a unique derivation job when an extraction result is committed in a Space. The dedicated restricted worker (`python -m app.services.derivation_worker`) claims with a hashed, login-bound lease, checkpoints the existing versioned chunks and embedding batches, and marks the result indexed only after every chunk has its required vector. PostgreSQL maintains the lexical GIN and cosine HNSW indexes. A real AnyAPI URL extraction automatically dispatched and a separate worker process called OpenRouter and completed indexing. Two concurrent claims yielded one assignment. Invalid provider credentials failed and retained the chunk set; a committed batch of 16 vectors was replayed without duplicates; after lease expiry another processor completed the missing batches without new extraction. Stale and cross-role writes were denied. Removing the final membership cancelled indexing and re-adding it resumed the existing job. The restricted API reported the completed indexing status and excluded text and vectors; the frontend typecheck passed. The pre-existing scoped, cancellation, sync, import and webhook harness passed again, and the API suite passed 138 tests with no failures or skips. All 12 derivation-related functions have PUBLIC EXECUTE revoked. Phase 1 is complete for the verified baseline pipeline on the disposable branch; advanced normalization, hierarchical chunking and retrieval remain subsequent phases.

## Status

-   [x] Expose pending, processing, completed, and failed states.
-   [x] Publish status changes through existing SSE.
-   [x] Avoid idle polling and unnecessary repeated status requests.
-   [x] Keep status responses lightweight; do not return extracted text
    or vectors.

**Deliverable:** Reliable Space-triggered asynchronous orchestration.

------------------------------------------------------------------------

# 4. Phase 2 --- Source acquisition and extraction

Implement source adapters that feed a common normalization contract.

## Webpages

-   [x] Fetch and extract readable page/article content.
-   [x] Capture title, canonical URL, source/domain, author, and
    publication date when available.
-   [x] Remove navigation, advertisements, boilerplate, and irrelevant
    page elements.
-   [x] Preserve headings, lists, tables where practical, links, and
    content order.
-   [x] Retain the original URL and useful source references.
-   [x] Handle redirects, unsupported pages, rate limits, and fetch
    failures explicitly.

## PDFs and documents

-   [x] Extract text from PDFs.
-   [x] Support DOCX and TXT.
-   [x] Preserve page boundaries and page numbers.
-   [x] Preserve headings, lists, and tables where practical.
-   [x] Detect scanned/image-only PDFs and invoke OCR only when needed.
-   [x] Preserve document metadata and original file references.

## Images and OCR

-   [x] Run OCR on images added to a Space.
-   [x] Preserve reading order and text-block boundaries where
    available.
-   [x] Retain image metadata and object-storage reference.
-   [x] Distinguish OCR text from human-authored text.

## User-provided text

-   [x] Ingest saved/pasted text directly.
-   [x] Preserve title, source, and any user-provided context.

## Social content --- later source-adapter expansion

-   [x] LinkedIn profile and post extraction.
-   [x] X profile and post extraction.
-   [x] Instagram profile and post extraction.
-   [x] Reel transcription where supported.
-   [x] Capture author/profile identity, post URL, publication date, and
    available engagement metadata.
-   [x] Preserve relationships between a profile and its posts.
-   [x] Use existing Apify or other approved providers where
    appropriate.
-   [x] Run social scraping only after an item is added to a Space.

**Disposable-branch verification:** Migrations 053–057 add immutable captured-text snapshots, scoped text and document metadata access, preserve verified-upload version creation, distinguish source failure codes, retain partial source results, and fence version refreshes to current Space memberships. A live captured-text job used its original version after the saved item was edited, with title and context preserved. The revised item retained scoped processing and produced a separate result. Adding its current revision to a second Space reused the same extraction; editing it after removal from every Space produced no job, and re-adding that new revision created one scoped job. The real IANA webpage returned readable Markdown with headings, tables and links; source URL/domain/title were persisted. Adapter tests verify author/date when supplied in HTML or JSON-LD metadata, canonical URL resolution, ad and navigation exclusion request settings, and explicit unsupported, HTTP error, rate-limit and connection failure handling.

Five synthetic documents (native PDF, scanned PDF, DOCX, TXT, PNG) were uploaded to the private disposable fixture bucket and downloaded through real connector-issued signed URLs. The restricted broker lease authorized each matching object, size and SHA-256 matched, and each actual scoped processor produced searchable output with its original filename and manifest reference. The scoped test substituted the connector-signed storage transport for the broker HTTP listener; the broker database authorization and downloaded bytes were real. Local parser tests verify mixed-PDF page-specific OCR, headings, tables, and OCR block/line provenance.

Real AnyAPI profile and post calls succeeded for public LinkedIn, X, and Instagram fixtures. The final run stored 20 attributed and dated posts with available metrics per profile; all three individual post adapters captured author and engagement data. Instagram returned three transcripts in the final run (four in the first run); unavailable transcripts were recorded as a partial result. Collection-only fixtures created zero extraction jobs. The final API regression passed 151 tests with zero skips or failures, including the real Tesseract and scanned-PDF tests. Frontend TypeScript passed.

**Deliverable:** Source-specific acquisition and extraction that produce
consistent normalized content.

------------------------------------------------------------------------

# 5. Phase 3 --- Normalized content and provenance

-   [x] Define one normalized document/content representation for all
    adapters.
-   [x] Preserve owner ID, saved item ID, content version ID, source
    type, original URL/file reference, title, and metadata.
-   [x] Preserve extraction provenance, provider/method, extraction
    timestamp, and relevant configuration version.
-   [x] Preserve source structure: headings, sections, page numbers,
    post IDs/URLs, timestamps, and other locators where available.
-   [x] Distinguish original source content, extracted text, generated
    summaries, OCR output, and model-generated enrichment.
-   [x] Keep raw/original files in object storage; do not put large
    original binaries in PostgreSQL.
-   [x] Do not overwrite original source or upload data.
-   [x] Ensure all derived content can be traced back to a saved item
    and exact content version.
-   [x] Preserve existing verified-input, recipe-key, fingerprint, and
    extraction-reuse semantics.

**Deliverable:** Versioned, traceable, source-grounded content ready for
chunking.

Migration 058 attaches `extraction_results.normalized_content` version 1 to
new immutable results. It stores the source and exact input binding,
extraction recipe and provenance, and ordered content blocks. Webpages keep
their Markdown structure. Documents keep parser-provided block and page
locators, including OCR positions. Social blocks keep post metadata and
explicit transcript origin. Pasted text is identified as captured text.
Generated summaries and model enrichments remain in
`space_item_enrichments`. Uploaded bytes remain in object storage and the
normalized result references the input manifest. Historical results retain
their existing representation and stay available to the current derivation
worker. A new extraction of an older item creates the version 1 representation.

**Disposable-branch verification:** The API suite passed 160 tests, including
rollback-only normalization checks against real Phase 2 webpage, native and
scanned PDF, DOCX, image, captured text, social profile and post fixtures.
The tests checked version and owner binding, preserved input fingerprints and
original result data, and verified the normalizer's restricted privileges.
A fresh AnyAPI URL result retained its provider evidence and
`provider_unverified` provenance, and live OpenRouter indexing linked its
chunks back to the exact normalized result and content version. The
restricted API exposed the result only to its owner.

------------------------------------------------------------------------

# 6. Phase 4 --- Structure-aware hierarchical chunking

## Recommended V1 strategy

Use **structure-aware hierarchical chunking with semantic boundaries**,
not blind fixed-character splitting.

Starting configuration (make configurable and validate against retrieval
evaluations): - Parent section: approximately **1,200--1,800 tokens**. -
Child retrieval chunk: approximately **400--600 tokens**. - Child
overlap: approximately **50--80 tokens**, only where needed. - Prefer
natural boundaries; do not pad short meaningful passages to hit a target
size. - Embed child chunks. Retain parent sections for context
expansion.

## Chunking behavior

-   [x] Split in this order where structure exists: document
    sections/headings → paragraphs → sentences → token-limit fallback.
-   [x] Keep related paragraphs together where they form one coherent
    idea.
-   [x] Avoid splitting sentences, list items, code blocks, or tables
    unnecessarily.
-   [x] Create parent-child relationships for long structured documents.
-   [x] Keep short standalone units (for example, a short social post)
    as one chunk rather than splitting them.
-   [x] Version chunking configuration and implementation.
-   [x] Generate stable chunk identifiers for the same source version
    and chunking configuration.
-   [x] Store token count, chunk order, parent reference, and source
    locator.
-   [x] Prevent duplicate chunk creation on retries.

## Source-specific chunking rules

-   [x] **Webpages/articles:** split by heading and section; preserve
    heading hierarchy and paragraph order.
-   [x] **PDFs:** preserve page number and section; avoid mixing
    unrelated pages or sections.
-   [x] **Tables:** preserve table headers with their rows; split large
    tables by row groups while repeating header context.
-   [x] **LinkedIn/X posts:** normally one post per content unit; split
    only long posts at meaningful boundaries.
-   [x] **Profiles:** keep profile/bio information distinct from
    individual posts; preserve profile-to-post relationships.
-   [x] **Instagram/Reels/transcripts:** keep each post/Reel as a
    distinct source unit; retain timestamps for transcript segments when
    available.
-   [x] **OCR:** preserve reading order and group related text blocks;
    retain page/image coordinates or block references when available.
-   [x] **User text:** preserve user-authored structure and paragraphs.

## Chunk metadata

Each chunk must be traceable to the following.

-   [x] Owner and saved item.
-   [x] Exact content version and extraction result.
-   [x] Source type and source URL/file.
-   [x] Chunking version and chunk order.
-   [x] Parent chunk/section where applicable.
-   [x] Heading/section and page/post/time locator where applicable.
-   [x] Token count and content hash.

**Deliverable:** Reusable, source-aware parent/child chunks. Chunking
changes must not require source re-extraction.

Migration 059 adds hierarchy, token count, and source locators to the
existing chunk tables. The worker defaults to 1,500 parent tokens, 500
child tokens, and up to 64 tokens of overlap at the oversized-sentence
fallback. Counts use `cl100k_base`. The worker accepts
`--parent-tokens`, `--child-tokens`, and `--overlap-tokens`; use one
configuration across workers. Deployment needs the tokenizer vocabulary
cached or downloadable on first use.

The maintenance command `python -m app.services.content_derivation --subject
<owner> rechunk-hierarchical <result-id>` queues an existing result with
current Space membership. A configuration change creates a different
chunk set. Existing chunk sets and vectors remain available, and only
child chunks in the active set are sent for embedding. Chunk offsets are
relative to the assembled parent, with original page, block, heading,
post or transcript locators stored separately when available. Repeated
headers and fallback overlap are reflected in the stored text and hash.

**Disposable-branch verification:** 167 API tests passed. Source fixtures
verified heading paths, paragraph grouping, page and OCR locators, repeated
table headers, post/profile boundaries, transcript timestamps, and
Unicode-safe token fallback. The live AnyAPI/OpenRouter run verified
child-only embeddings, chunk hashes, traceability to the exact result,
cross-owner denial, provider failure recovery, replay without duplicates,
and requeue from stored content with stable IDs. Ranking quality and
chunk-size tuning against the retrieval corpus remain Phase 6 work.

------------------------------------------------------------------------

# 7. Phase 5 --- Embeddings and indexing

## Embeddings

-   [x] Implement an embedding service independent of source extractors.
-   [x] Keep provider and model configurable.
-   [x] Generate embeddings in batches.
-   [x] Store model identifier, dimensions, and embedding
    configuration/version.
-   [x] Never compare vectors produced by incompatible models or
    dimensions.
-   [x] Avoid regenerating embeddings when exact chunk content and
    embedding configuration already have a valid embedding.
-   [x] Handle rate limits, retries, and partial batch failures.
-   [x] Support re-embedding when the model changes without repeating
    source extraction.

## Indexing

-   [x] Use pgvector if supported by the current Neon setup.
-   [x] Add PostgreSQL full-text indexing for exact words, names,
    phrases, and identifiers.
-   [x] Ensure indexes support owner/Space filters and common retrieval
    patterns.
-   [x] Keep large extracted payloads and original binaries out of
    ordinary query responses.
-   [x] Measure index size, query performance, and Neon transfer.

**Deliverable:** Versioned vector and lexical indexes over child chunks.

**Disposable-branch verification:** Migration 060 keys vectors by owner,
chunk, provider, model, dimension and embedding version. Defaults remain
OpenRouter and `openai/text-embedding-3-small` at 1,536 dimensions. A
live OpenRouter `openai/text-embedding-3-large` run at 512 dimensions
stored a second configuration from the same chunks and created no
extraction job. The driver also supports OpenAI's endpoint, verified
with a controlled response. Changing the configuration uses
`EMBEDDING_PROVIDER`, `EMBEDDING_MODEL`, `EMBEDDING_DIMENSIONS` and
`EMBEDDING_VERSION` with the matching provider credential.

The worker tests passed exact content reuse across same-owner chunk sets,
restart after checkpoint, stale-write rejection, and persistence of valid
partial-batch vectors. A simulated HTTP 429 exercised the actual
database retry schedule and honored `Retry-After`. Restricted query tests
verified wrong-owner and wrong-Space denial, exact words and quoted phrases,
numbered identifiers, compatibility filters and dimension rejection.
The scoped vector primitive scores compatible candidates exactly. The
default configuration also has a partial HNSW index; approximate ranking
and production-scale benchmarking remain Phase 6 work.

Seven queries each over one live fixture hit measured median Neon
client round trips of 55.9 ms lexical and 54.0 ms vector. Returned column
values were 75 and 73 bytes respectively, excluding PostgreSQL/TLS
framing, query uploads and billed transfer. Responses contained IDs and
scores only. At measurement time the disposable branch reported 24 KiB
for the child lexical index, 304 KiB for HNSW, 32 KiB for the configuration
index and 32 KiB for the Space-scoping index. Full API regression passed
171 tests with zero failures or skips.

------------------------------------------------------------------------

# 8. Phase 6 --- Retrieval service designed for frontier models

The MCP client model should not need to understand Contexo's database
schema, chunk tables, embedding implementation, or extraction workflow.
It should receive concise, well-labelled evidence and clear source
references through a small set of purpose-built retrieval operations.

## Retrieval behavior

-   [x] Implement one canonical server-side retrieval service used by
    both the application and future MCP tools.
-   [x] Accept a natural-language query and an authorized Space scope.
-   [x] Perform hybrid retrieval: vector similarity + PostgreSQL
    full-text search.
-   [x] Apply owner and Space authorization before returning results.
-   [x] Combine, deduplicate, and rank candidate chunks server-side.
-   [x] Support metadata filters: source type, date range, content type,
    and specific source where available.
-   [x] Retrieve parent/neighbor context for strong child matches
    without returning entire documents by default.
-   [x] Prefer diverse relevant sources when several documents cover the
    same subject.
-   [x] Return fewer high-quality evidence passages rather than a large
    dump of weak matches.
-   [x] Include enough source metadata for the model to cite and
    distinguish evidence.
-   [x] Make ranking, thresholds, result limits, and context budgets
    configurable and measurable.
-   [x] Do not expose raw database queries or unrestricted table access
    to MCP clients.

## Retrieval response contract

Each returned evidence item is labelled and includes the following where
available.

-   [x] Stable evidence/chunk ID.
-   [x] Relevant text passage.
-   [x] Parent/section context or a way to fetch it.
-   [x] Source title and source type.
-   [x] Original URL or file reference.
-   [x] Author/profile and publication date.
-   [x] Page number, heading, post URL, or transcript timestamp.
-   [x] Saved item/content version reference.
-   [x] Relevance signals. Raw similarity scores are omitted.
-   [x] Clear indication of missing or unavailable metadata.

Do not return embedding vectors, internal credentials, unrelated owner
data, or huge raw documents in normal search results.

## Context expansion

-   [x] Provide a way to fetch more context around a matched passage.
-   [x] Allow fetching the parent section or adjacent chunks by evidence
    ID.
-   [x] Allow fetching source metadata/details by saved-item or source
    reference.
-   [x] Enforce the same owner and Space authorization on every
    expansion request.
-   [x] Apply response-size limits so the model can request more only
    when needed.

## Retrieval quality and ambiguity

-   [x] Handle exact-name, keyword, semantic, and broad conceptual
    queries.
-   [x] Support queries combining multiple concepts or asking for
    comparisons across sources.
-   [x] Avoid treating similarity score as proof of factual correctness.
-   [x] Return source diversity and coverage information where useful.
-   [x] Return explicit empty/low-confidence results when evidence is
    insufficient; do not fabricate an answer.
-   [x] Preserve conflicting evidence rather than silently merging
    contradictory claims.
-   [x] Distinguish source facts from generated summaries or enrichment.
-   [x] Keep retrieval deterministic enough to evaluate and debug.

**Deliverable:** A model-independent retrieval service with a stable,
compact evidence contract.

The application calls the canonical Python service through
`POST /api/v1/retrieval/search`,
`GET /api/v1/retrieval/evidence/{id}/context`, and
`GET /api/v1/retrieval/sources/{item_id}`. Search takes `space_ids` in
the body. Context and source expansion accept repeated `space_ids` query
parameters. The future MCP adapter can call the same service. No SQL or
credentials are accepted from callers.

Ranking uses reciprocal-rank fusion, exact-text deduplication and
first-pass source diversity. The service returns match signals and
coverage counts. A semantic provider failure switches to explicit
lexical mode. Date filters use publication date when available, then
the saved item's date. Limits and weights are configured with
`RETRIEVAL_*` settings. The default passage budget is 6,000 characters
across search results and 3,500 for context expansion.

**Disposable-branch verification:** 178 API tests passed. The live
synthetic evaluation verified exact-name, keyword, semantic and
cross-source queries. The four-query timed run achieved 1.00 Recall@3
in both modes, with a 1.32-second median hybrid round trip including
OpenRouter. A separate no-keyword-overlap paraphrase on the same corpus
returned the expected source via semantic matching while lexical search
returned no evidence. The two conflicting runtime claims remained
separate, and an unrelated query returned `no_evidence`. Filters,
bounded parent/neighbor passages, source citations, repeat ordering, and
wrong-Space and cross-owner denial passed using restricted API
credentials. These measurements cover a small labelled synthetic corpus.

------------------------------------------------------------------------

# 9. Phase 7 --- FastMCP server and frontier-model tool design

**Framework decision: use FastMCP for Python.** The FastMCP server is an
adapter over Contexo's existing backend/retrieval services. It must not
implement a second retrieval engine or bypass application authorization.

## FastMCP setup and integration

-   [x] Review current official FastMCP documentation:
    https://gofastmcp.com/
-   [x] Inspect the current FastMCP stable release and pin an exact
    compatible version; do not blindly install a prerelease.
-   [x] Add FastMCP to the Python dependency management used by the
    repository.
-   [x] Decide, based on the existing FastAPI deployment, whether to
    mount/integrate FastMCP with FastAPI or run it as a separately
    deployed HTTP MCP service.
-   [x] Document the chosen deployment topology and rationale.
-   [x] Configure the appropriate remote HTTP transport for hosted MCP
    access.
-   [x] Keep local development/client transport support separate where
    useful.
-   [x] Keep FastMCP-specific code in a dedicated MCP adapter/module,
    separate from retrieval business logic.
-   [x] Reuse the canonical retrieval service from Phase 6.
-   [x] Use FastMCP's documented server, tool, transport,
    authentication, and authorization APIs for the pinned version.
-   [x] Add health/readiness and structured logging appropriate to the
    chosen deployment.
-   [x] Keep secrets and credentials server-side.

## Authentication and authorization

-   [x] Define how external MCP clients authenticate to Contexo.
-   [x] Review FastMCP authentication and authorization documentation
    for the selected deployment.
-   [x] Map the authenticated principal to Contexo's internal
    `app_users` identity.
-   [x] Derive owner identity from the authenticated connection, never
    from a model-supplied `owner_id`.
-   [x] Validate every requested Space against the authenticated user's
    ownership/membership.
-   [x] Apply the same authorization to search, context expansion, and
    source-detail tools.
-   [x] Do not rely on tool descriptions or model behavior for access
    control.
-   [x] Test invalid tokens, expired credentials, revoked access, and
    cross-user access denial.
-   [x] Do not expose database credentials or unrestricted database
    access to MCP clients.

## Initial tool set

Keep the initial tool set small and non-overlapping. Final names and
schemas must be validated against real model behavior.

-   [x] `list_spaces`: list only Spaces the authenticated user can
    access, if Space discovery is needed.
-   [x] `search_space_knowledge`: primary hybrid semantic/keyword search
    within one or more explicitly authorized Spaces.
-   [x] `get_evidence_context`: fetch parent/neighbor context for
    evidence returned by search.
-   [x] `get_source_details`: fetch metadata and source details for a
    saved item/evidence reference.
-   [x] Add tools only when a real use case cannot be handled clearly by
    these operations.

## Tool descriptions and schemas

For every tool:

-   [x] Write a precise description.
-   [x] State when to use it and when another tool is appropriate.
-   [x] Explain the supported Space scope.
-   [x] Distinguish required and optional parameters.
-   [x] Use precise parameter names and explicit enums where appropriate.
-   [x] Provide sensible defaults and bounded result limits.
-   [x] Derive identity and authorization claims server-side.
-   [x] Explain returned fields, evidence IDs, and context expansion.
-   [x] Keep tool purposes distinct.
-   [x] Include representative tool-selection examples in developer documentation.
-   [x] Generate and validate tool schemas with the pinned FastMCP version.

## Tool output

-   [x] Return compact structured results with clearly named fields.
-   [x] Include evidence text and source/citation metadata together.
-   [x] Give each result a stable evidence reference usable by context
    expansion.
-   [x] Separate search results, source metadata, and expanded context.
-   [x] Include clear statuses such as `ok`, `no_evidence`, or a
    recoverable error.
-   [x] Explain partial, truncated, or missing metadata.
-   [x] Do not return huge arrays, raw embeddings, raw database rows, or
    irrelevant metadata.
-   [x] Ensure initial results are useful even if the model does not
    make a follow-up call.

## Frontier-model tool-selection evaluation

-   [x] Test with intended MCP clients/frontier models.
-   [x] Test exact lookup, broad research, comparison, follow-up, and
    citation requests.
-   [x] Test whether the model selects search versus context expansion
    versus source details correctly.
-   [x] Test whether it supplies valid arguments and respects result
    limits.
-   [x] Test ambiguous Space selection and whether the model asks for
    clarification.
-   [x] Test empty results and insufficient evidence behavior.
-   [x] Measure wrong-tool selection, unnecessary tool calls, and answer
    citation quality.
-   [x] Refine descriptions and schemas based on observed failures, not
    guesswork.

**Deliverable:** A secured FastMCP server exposing a small, documented,
model-friendly retrieval interface.

**Disposable-branch verification:** Phase 7 completed with FastMCP 4.2.10
and migration 061. The four tools are exposed through authenticated
Streamable HTTP and reuse the Phase 6 retrieval service. Live restricted
database checks confirmed token digest isolation, RLS and revocation.
The FastMCP HTTP client verified token issuance, rejection of invalid and
expired credentials, cross-owner denial, schema limits, readiness, and
revocation on an already connected client. The full API regression suite
passed 184 tests with zero failures or skips; dependency validation passed.

Real OpenRouter evaluations with GPT-5.4 mini and Claude Sonnet 4.6 each
passed six of seven scenarios on the initial full run, with zero wrong-tool,
unnecessary or invalid calls and all four expected citations present per
model. Both remaining answer-format cases passed targeted retests after
normalizing equivalent date and duration formats. All seven scenarios
have therefore passed for each model across verified runs. The evaluator
and deployment instructions are in `apps/api/scripts/verify_phase7_mcp.py`
and [docs/mcp-retrieval.md](docs/mcp-retrieval.md). Tests used synthetic
evidence on `codex-scoped-lease-implementation`. Public hosting and
OAuth-only desktop connectors remain outside the verified deployment;
the tested transport supports clients that supply a bearer header.

------------------------------------------------------------------------

# 10. Phase 8 --- API and frontend integration

## API

-   [x] Add or update the operation that triggers ingestion through
    Space membership.
-   [x] Add lightweight ingestion status and error endpoints.
-   [x] Add retry operation for failed ingestion.
-   [x] Add authorized access to extracted content/source details where
    required.
-   [x] Expose the canonical retrieval service to internal application
    callers.
-   [x] Do not return embeddings or large extracted payloads in ordinary
    responses.

## Frontend

-   [x] Display pending, processing, completed, and failed states.
-   [x] Show actionable errors and retry controls.
-   [x] Update status through existing SSE.
-   [x] Keep Collection operations lightweight.
-   [x] Avoid unnecessary polling and repeated full-content requests.

**Deliverable:** Integrated Space ingestion experience.

**Disposable-branch verification:** The integration keeps one SSE connection
per visible Space view, including its Items tab, with reconnect backoff and
no periodic extraction-status polling. The Space API provides lightweight
status/error summaries, coalesced extraction retries, a separate indexing
retry for failed derivation jobs, and on-demand extracted text with source
URL and provenance. Internal callers retain the canonical retrieval routes.

`apps/api/scripts/verify_phase8_integration.py` passed using real restricted
API credentials and HTTP/SSE over loopback with Neon LISTEN/NOTIFY on
`codex-scoped-lease-implementation`. Saving a URL created zero extraction
jobs until Space membership was added. One SSE connection observed queued,
running, failed, retried, completed and indexing states. Duplicate retries
created one active extraction job and one derivation job; indexing retry
created no new extraction. Cross-owner status, stream, content, retry and
retrieval requests were denied. A 27 KB synthetic excerpt was available on
demand while both ordinary item and status responses remained below 3 KB.

The isolated browser preview used the signed-in application and a dedicated
Phase 8 Space. Without refreshing, it displayed queued, processing, failed,
both retry controls, completed progress, the extracted-text dialog, source
link, provenance warning and indexing queued after an indexing-only retry.
Worker state transitions and evidence were controlled synthetic fixtures
for this UI verification; real provider and indexing processing were verified
in earlier phases. The full API regression suite passed 184 tests, zero
failures or skips, and the frontend TypeScript check passed. Temporary
preview processes were stopped. Development and production databases and
workers were left untouched.

------------------------------------------------------------------------

# 11. Phase 9 --- Evaluation, testing, and optimization

## Ingestion correctness

-   [x] Test every source adapter and supported file type.
-   [x] Test OCR and transcript provenance.
-   [x] Test chunk boundaries on representative long and short
    documents.
-   [x] Test parent/child relationships and source locators.
-   [x] Test extraction reuse across Spaces.
-   [x] Test that removing Space membership does not delete reusable
    content.
-   [x] Test content-version changes and failed refresh behavior.
-   [x] Test retries, lease recovery, deduplication, and idempotency.

## Retrieval evaluation set

Create a small, manually reviewed dataset of realistic questions and
expected evidence from representative Contexo Spaces.

-   [x] Include exact fact/name/date lookups.
-   [x] Include conceptual and semantic questions.
-   [x] Include questions requiring evidence from multiple saved
    sources.
-   [x] Include comparisons and synthesis questions.
-   [x] Include questions whose answer is not present.
-   [x] Include conflicting or outdated source examples.
-   [x] Include long PDFs, webpages, short posts, profiles, and OCR
    content.
-   [x] Record expected relevant evidence IDs and acceptable citations.

## Retrieval metrics

-   [x] Measure Recall@K for relevant evidence.
-   [x] Measure MRR or nDCG for ranking quality.
-   [x] Measure citation/source correctness.
-   [x] Measure answer-support coverage and unsupported-answer rate.
-   [x] Measure empty-result behavior when evidence is absent.
-   [x] Measure latency, context size, and retrieval cost.
-   [x] Compare vector-only, lexical-only, and hybrid retrieval.
-   [x] Tune chunk sizes, overlap, ranking, and context expansion using
    evaluation results.

## MCP evaluation

-   [x] Test whether models choose the correct FastMCP tool.
-   [x] Test whether models supply the right arguments.
-   [x] Test whether returned evidence is sufficient to answer.
-   [x] Test whether citations point to the correct source and location.
-   [x] Test multi-step retrieval: search → expand context → answer.
-   [x] Track tool-call count, wrong-tool rate, latency, and token
    usage.
-   [x] Keep a regression set so changes to tool descriptions, schemas,
    chunking, or ranking can be compared.

## Security and operations

-   [x] Test RLS and cross-user read/write denial using restricted
    roles.
-   [x] Test Space membership authorization on search and context
    expansion.
-   [x] Verify API, worker, and MCP credentials remain server-side.
-   [x] Measure ingestion duration and failure rates.
-   [x] Measure Neon network transfer and database read/write volume.
-   [x] Measure object storage and embedding-provider costs.
-   [x] Optimize batch sizes and avoid unnecessary database round trips.

**Deliverable:** Repeatable quality, security, latency, and cost
evaluation.

**Disposable-branch verification (19 December 2026).** The final API
suite passed 193 tests, with zero failures or skips. Nine added tests
exercise JPEG/JPG, GIF, WebP, TXT, HTM and valid synthetic compound-file
containers for DOC, XLS and PPT. The legacy Office parser is a text-recovery
adapter; those fixtures verify recovery from real compound-file bytes, not
Office layout fidelity. Earlier live Phase 2 provider tests cover public
LinkedIn, X, Instagram and webpage extraction, and the current suite verifies
adapter normalization, real OCR, transcript provenance and chunk locators.
The restricted scoped-lease harness passed concurrency, expiry, retries,
replay, refresh retention, membership cancellation, mixed-mode fencing, sync,
webhook and import authorization. The live saved-text harness again verified
immutable capture versions, cross-Space reuse and zero Collection-only jobs.

`apps/api/scripts/verify_phase9_quality.py` contains ten labelled synthetic
sources (including a long PDF, OCR, social post with timestamped transcript,
profile and conflicting dated policies) and eleven manually reviewed questions.
The benchmark writes actual embeddings through a restricted derivation login.
Source payloads are synthetic so quality evaluation does not send private
saved content to the model. The identifier expectations are resolved from the
current immutable result and logged with acceptable citations on every run.
The initial reference evidence IDs are recorded below; URLs are under
`https://example.invalid/` and each expected source is the corresponding path.

| Case | Expected source path(s) | Reference evidence ID(s) |
| --- | --- | --- |
| Audit identifier | audit | `5bb0600f-962b-eca4-a659-1f4cde9cb6c6` |
| Semantic | canopy | `1b1414a5-fdb1-08ff-f67e-9dc04a1738f7` |
| Comparison | trial-a, trial-b | `381122bf-455b-f2aa-0fb4-87b24c5823a7`, `fbdaf24f-7f4a-93cd-4977-1c1edc1497c8` |
| Conflict | policy-old, policy-new | `5ea86805-b70f-381c-1a50-ea380dfc9b7a`, `894863d8-b84a-b2a7-941c-8ac71083d9c8` |
| Current policy | policy-new | `894863d8-b84a-b2a7-941c-8ac71083d9c8` |
| PDF page 7 | handbook | `af9a658b-000d-bafc-e369-66ea98f68cfb` |
| OCR block | ocr | `47051361-7e76-f86f-4e72-85491cd08661` |
| Post and transcript at 12 s | post | `e5e9160f-3193-fa8c-49f1-f6eb6fcea64a` |
| Profile | profile | `079abd49-156b-9fcd-2915-3f382f5c3c54` |
| Absent specification | none | none |

| Retrieval mode | Recall@6 | MRR | Citation checks | Median DB search before/after | Median response |
| --- | --- | --- | --- | --- | --- |
| Lexical | 1.000 | 1.000 | 12/12 | 304/227 ms | 1,117 B |
| Vector | 1.000 | 1.000 | 12/12 | 339/287 ms | 939 B |
| Hybrid | 1.000 | 1.000 | 12/12 | 327/282 ms | 1,128 B |
| Hybrid, 0.55 similarity | 1.000 | 1.000 | 12/12 | 331/289 ms | 1,128 B |

All modes correctly returned no evidence for the absent question. DB search
timings exclude embedding network latency; the separate live answer review
measured hybrid retrieval (including query embeddings) at 1.193 s median,
with median evidence context of 497 bytes. Manual review of the GPT-5.4 mini
answers found 10/10 answerable questions supported by the returned evidence,
correct abstention on the remaining question, and zero unsupported factual
answers. The small, deliberately labelled corpus is a regression baseline;
these perfect retrieval scores do not establish general production recall.

For MCP, the mounted FastMCP HTTP harness passed token issuance, invalid and
expired token rejection, argument limits, cross-owner denial for search and
context, and revocation. The regression set now includes search followed by
parent expansion and answer synthesis. GPT-5.4 mini passed 7/8 exact tool
sequences (one redundant exact-lookup search; the answer was supported), with
10 tool calls, 0 wrong tools, 0 invalid arguments, 25,926 prompt tokens and
2,212 completion tokens over 36.40 s. Claude Sonnet 4.6 passed 8/8 with 9
calls, 0 wrong tools, 0 invalid arguments, 37,792 prompt tokens and 2,974
completion tokens over 76.15 s. All five required source URL checks passed
for each model, including multi-step search and expansion. Page, OCR and
timestamp locator correctness was separately verified in the retrieval set.

Optimization retained the 500-token child, 1,500-token parent and 64-token
overlap settings. Smaller 350/1,200/48 yielded 15 children versus 14 for
the default and 13 for larger 650/1,800/80. Threshold 0.55 produced no gain
on this corpus. Parent expansion at 2,000, 3,500 and 5,000 characters
remained bounded; the default 3,500 retains more context than 2,000 without
increasing the existing response cap. A real batch-size comparison over the
same 14 passages measured 13.75 s (14 requests) at size 1, 5.41 s (4 requests)
at size 4 and 1.48 s (1 request) at size 16; all embedded 1,828 tokens at
$0.00003656 per run. This confirms the existing batch cap of 16. Combining
candidate existence and lexical ranking into one SQL statement saves one
database round trip per eligible search, with unchanged evaluation metrics.

Operations measurements on the disposable branch: ten benchmark derivations
completed with zero failures, median 5.55 seconds per job. Live prior provider
fixture attempt records showed 36 completed, one partial and one failed
(mean durations by completed kind: webpage 2,393 ms, text 3,407 ms, post
4,270 ms, profile 22,802 ms). Embedding usage for one ten-source benchmark
including its query batch was 930 provider-reported tokens, eleven requests
and $0.00001860. The fixture storage bucket held ten objects occupying 21,245
bytes, and a real 30-byte signed download returned HTTP 200 with the expected
SHA-256. The organization is on the Free plan, which includes 5 GB of object
storage per project. The equivalent paid storage estimate at $0.023/GB-month
is approximately $0.00000049/month for that fixture volume, excluding egress.
See [Neon storage limits](https://neon.com/docs/storage/overview) and
[Neon Launch pricing](https://neon.com/guides/neon-launch-plan-vs-cloudflare-d1-workers-paid).

**Network transfer verification:** Database-wide `pg_stat_database` counter deltas
over the benchmark and concurrent regression interval were 142 blocks read,
1,087,839 buffer hits, 21,886,208 tuples returned, 507,581 tuples fetched,
401 inserted, 254 updated and 20 deleted. Application response sizes were
measured above. The optional quality harness TCP relay additionally measured
actual TLS traffic for an isolated restricted connection to the disposable
Neon endpoint. Eleven retrieval requests transmitted 409,301 bytes to Neon
and received 20,158 bytes; one rollback-only update transmitted 231 bytes
and received 217 bytes. The original TLS host and SSL mode were preserved,
and the client verified an active TLS connection. This directly measures
the benchmark network traffic without relying on an estimate. Neon branch
consumption returned "This endpoint requires a v3 paid plan," so aggregate
billed branch traffic is unavailable on the current Free plan. No plan change
was made. All Phase 9 acceptance criteria are verified.

------------------------------------------------------------------------

# 12. Non-negotiable engineering requirements

-   [x] Deep ingestion is triggered only by Space membership, never by
    Collection capture alone.
-   [x] Do not break existing Collection or Space workflows.
-   [x] Reuse extracted content and embeddings across Spaces when
    provenance/configuration match.
-   [x] Removing Space membership must not delete reusable content.
-   [x] Preserve owner-scoped access controls and RLS.
-   [x] Preserve source provenance and content-version relationships.
-   [x] Keep extraction, chunking, and embedding independently
    versioned.
-   [x] Make processing idempotent, observable, and retryable.
-   [x] Keep source adapters and providers replaceable.
-   [x] Keep FastMCP as the MCP protocol adapter; keep retrieval logic
    in the canonical backend service.
-   [x] Keep MCP tools small, explicit, and model-friendly.
-   [x] Never expose unrestricted database access through MCP.
-   [x] Avoid unnecessary tables and architectural complexity.
-   [x] Never modify production without explicit approval.
-   [x] Test migrations on a disposable Neon branch before development
    rollout.
-   [x] Do not silently change existing database contracts.

------------------------------------------------------------------------

# 13. First end-to-end milestone

Complete one working vertical slice before implementing every extractor
or social adapter.

-   [x] Save a webpage URL to Collection.
-   [x] Confirm that only lightweight metadata is captured.
-   [x] Add the URL to a Space.
-   [x] Trigger an asynchronous ingestion job.
-   [x] Extract and normalize webpage content with provenance.
-   [x] Generate structure-aware parent/child chunks.
-   [x] Generate and persist child embeddings.
-   [x] Index content for full-text and vector search.
-   [x] Search the Space using the canonical retrieval service.
-   [x] Return concise evidence with stable IDs and source citations.
-   [x] Expand a matched result to its parent/neighbor context.
-   [x] Expose the retrieval operations through FastMCP tools.
-   [x] Authenticate the MCP request and verify Space authorization.
-   [x] Verify owner and Space access restrictions.
-   [x] Verify extraction/chunk/embedding reuse when the same item is
    added to another Space.
-   [x] Verify removing the item from one Space does not delete reusable
    data.

**Milestone complete:** A webpage moves from Collection to a Space, is
ingested asynchronously, chunked, embedded, indexed, retrieved with
source-grounded evidence, and exposed securely through FastMCP.

**Verified real vertical slice (19 December 2026).** The repeatable
`apps/api/scripts/verify_ingestion_milestone.py` test used a fresh synthetic
owner, a second owner and real IANA content. It saved the URL through the
authenticated Collection endpoint, checked zero jobs, added it to a Space,
and selected the scoped mode solely for that fixture. Independent restricted
dispatcher and processor logins obtained and processed the lease with live
AnyAPI. The resulting 2,348 characters had the correct owner, item, version,
binding and source. Provider evidence contained the verified output digest
and timestamps; provenance stayed `provider_unverified`.

The automatically dispatched restricted derivation worker called real
OpenRouter and persisted two parent chunks and ten child chunks with ten
vectors. This test explicitly used a smaller versioned 100-token child,
500-token parent and 16-token overlap configuration to exercise hierarchy on
the public page. The production defaults remain unchanged. Both lexical and
vector indexes were valid. The authorized retrieval API and FastMCP search
returned the same evidence ID and source, expanded its context, and rejected
the unrelated owner. Adding the same item to a second Space, removing the
first membership, removing the final membership and re-adding it preserved
the result and evidence identity. Exactly one extraction job, one result and
one derivation job existed throughout. This test establishes same-item reuse
without claiming cross-item exact-input reuse for a provider-fetched URL.

------------------------------------------------------------------------

# 14. Implementation tracking

  Phase                                                 Status
  ----------------------------------------------------- -------------
  Phase 0 --- Repository, Schema, and Retrieval Audit   Complete
  Phase 1 --- Ingestion Orchestration and Reliability   Complete
  Phase 2 --- Source Acquisition and Extraction         Complete
  Phase 3 --- Normalized Content and Provenance         Complete
  Phase 4 --- Hierarchical Chunking                     Complete
  Phase 5 --- Embeddings and Indexing                   Complete
  Phase 6 --- Frontier-Model Retrieval Service          Complete
  Phase 7 --- FastMCP Server and Tool Design            Complete
  Phase 8 --- API and Frontend Integration              Complete
  Phase 9 --- Evaluation, Testing, and Optimization     Complete

## Execution instructions for Codex

1.  Complete Phase 0 first and report the existing architecture before
    coding.
2.  Identify what already exists; do not recreate it.
3.  Read the official FastMCP documentation for the installed/pinned
    version before implementing the MCP adapter.
4.  Propose schema changes before writing migrations.
5.  Implement incrementally, validating each phase.
6.  Keep the first end-to-end milestone as the priority.
7.  Update this TODO as tasks are completed.
8.  Do not proceed past unresolved security, provenance, or
    data-integrity blockers.
9.  Implement the FastMCP server as the protocol adapter over the
    canonical retrieval service; do not duplicate retrieval logic.
10. Do not modify production.

### Scoped database lease milestone

- [x] Verify the six lease functions with one authenticated dispatcher, two authenticated processors, and scoped jobs for two distinct synthetic owners on disposable Neon.
- [x] Verify concurrent claims, cross-processor denial, expiry and reclaim, failure and retry, and duplicate completion rejection.
- [x] Verify that a login inheriting the legacy worker role can see and advance the legacy job while scoped jobs are hidden by RLS.
- [x] Remove PUBLIC execution from the eight existing definer trigger functions and verify trigger-driven fixture creation still works.
- [x] Exercise the full legacy worker loop and pre-existing running attempts against a mixed queue with controlled provider fixtures.
- [x] Integrate scoped provider evidence, private assignment delivery and the storage broker before runtime rollout.

Migrations 041 and 042 were applied to `codex-scoped-lease-implementation` only. `verify_scoped_leases.py` passed five grouped integration checks. The full API suite passed 131 tests and skipped two opt-in database tests. The processor registry is empty, temporary logins were dropped, and no scoped jobs are pending or running. Synthetic terminal rows remain on the disposable branch. The broader worker isolation rollout remains open.

### Scoped runtime milestone

- [x] Verify private HTTPS listener accepts the pinned mTLS client and rejects another client signed by the same CA.
- [x] Run the scoped processor against Neon with a controlled provider response and confirm atomic provider evidence persistence.
- [x] Verify live AnyAPI calls and job-bound signed GET on actual Neon Object Storage.
- [x] Run full legacy and scoped worker loops simultaneously and verify crash and retry recovery across processes.
- [ ] Persist broker-attested verified input evidence.

Migrations 043–044 introduced the runtime entry points. The first disposable-branch test used a controlled provider response. See the live verification results below and the worker security document for launch settings.

### Real URL ingestion verification

The disposable Neon database is at migration 047. The private fixture bucket and temporary credentials are scoped to this branch.

- [x] Verify a real URL moves from Collection through Space membership, dispatch, extraction and completed Space database status.
- [x] Verify a real disposable-branch storage download, size and SHA-256.
- [x] Verify the live AnyAPI response and retain `provider_unverified` for independently fetched URLs.
- [x] Verify crash, expiry, reassignment, concurrent processing and simultaneous mixed worker loops across real worker processes.
- [x] Verify stale capability and duplicate completion rejection with independent restricted database logins.

### Disposable storage and live URL checks

- [x] Provision private storage on the disposable branch and verify signed GET of a public-page fixture against size and SHA-256 (577 bytes).
- [x] Create a scoped job through real Collection and Space database paths, call live AnyAPI through the processor, and verify completed job and Space state plus owner, version, binding and source.
- [ ] Run one joined broker-to-provider path with evidence that AnyAPI processed the same bytes.
- [x] Verify the broker handles a missing object and retries once restored. Reject a real downloaded object whose SHA-256 disagrees with its manifest.
- [x] Use the authenticated application API to capture a URL, confirm zero jobs before Space membership, then observe running and completed stages on one SSE connection. Verify the content endpoint returns the persisted result.
- [x] Capture the test URL with the Contexo extension into Collection and verify that no extraction job is created.
- [x] Add a fresh saved URL to a Space and verify that a scoped job reaches Completed without refreshing.
- [x] Open `View extracted text` for the completed IANA test item and confirm the extracted text renders in the browser.

The `testing-123` fixture was verified on the disposable Neon branch. Its saved item predates Space membership, and its only job was created at or after membership. The job ran in legacy mode and its result contains 3,977 characters of extracted Markdown.

The follow-up `Space - Wikipedia` item in `testing-123` was also saved before membership, and its first extraction job was created at or after membership. Both the job and the Space state reached Completed. This job also ran in legacy mode.

The `Scoped browser verification 612c2ae366` test used the disposable branch. The fixture used the application save and Space membership services, confirmed zero jobs before membership, and routed its new job to an authenticated scoped processor. The same open Brave tab updated from Extracting text to Completed after releasing the provider call. View extracted text displayed the result, and the worker harness verified exactly one result. The browser extension capture criterion remains open.

Two authenticated scoped processor processes held separate jobs while the legacy process completed its own job. The test terminated processor A at an extraction barrier and advanced that fixture's lease expiry. Processor B reclaimed it and produced one result. A live AnyAPI authentication failure returned the job to the queue and its second attempt succeeded. Provider evidence and the SHA-256 of persisted result JSONB are committed with the result and keep provider-input provenance explicitly open. Full API regression with both PostgreSQL sync tests enabled passed 133 tests with no failures or skips.

## Final disposable verification and manual acceptance

On 19 December 2026, the disposable migration ledger was verified through
061 (all 23 migrations 039–061 present). Production and development schemas,
credentials and running workers were untouched. The real mixed-process
runtime harness now also starts with a pre-existing running legacy attempt.
It verifies the loop leaves the active attempt alone, then reclaims it after
fixture expiry while two scoped processors hold distinct jobs. The expired
attempt is abandoned, the recovered attempt completes once, and real provider
retry and scoped crash recovery pass again. The API regression suite passed
193/193 tests, both web and extension TypeScript checks passed, and the
isolated extension built successfully after fixing the existing Pinterest
candidate selection type error.

Two acceptance items remain open. The browser extension capture passed on
19 December 2026: the user saved `https://arxiv.org/html/2505.06246v1` using
the disposable test extension, and the disposable database showed zero Space
memberships and zero extraction jobs for the new Collection item before
membership. After the user added it to `Phase 8 browser verification`, the
single queued job was routed to an independently authenticated scoped processor
over mTLS. Real AnyAPI extraction returned 23,725 characters and its persisted
output digest matched. The automatically created derivation job ran in a
separate restricted worker, producing four parent chunks, 17 child chunks
and 17 OpenRouter embeddings (1,536 dimensions). Extraction, Space state and
indexing reached completed; authorized hybrid retrieval returned evidence for
that article. Only the selected job was processed. Broker-issued verified
input evidence is not yet persisted as an independent
attestation. The AnyAPI webpage endpoint currently fetches its own URL, so
the broker hash cannot establish which input bytes it consumed. Preserve
`provider_unverified` for such results and require separately attested input
before enabling exact-input reuse for independently fetched content. These
are explicitly documented limitations, not completed verification criteria.

### Manual checks before development rollout

The running isolated preview is at `http://localhost:3300`, with API and MCP
on `http://localhost:8300` and the disposable Neon database and its private
storage buckets. The test extension is in
`local-backups/manual-ingestion-preview/extension`, named **Contexo (Disposable Test)**.
It targets only the preview URLs for application requests. The normal installed
extension and development servers are unaffected. The temporary storage
credential expires 19 December 2026 at 19:30 UTC. Automatic import, sync and
extraction loops are paused to allow exact queue-boundary verification and
avoid processing unrelated fixture jobs.

1. Install the separate unpacked test extension in Brave. Save a fresh
   public URL through that extension, confirm it appears in Collection and
   report its title/URL before adding it to any Space so the database job
   count can be verified.
2. Create a new Space named `Manual ingestion verification`. Add that item,
   open the Extraction tab and confirm Queued appears. Report that it is
   queued so the specific disposable job can be routed to a scoped processor
   and indexed with the existing restricted derivation worker.
3. Leave the Space open and observe processing and completion without page
   refresh. Open the extracted-text dialog and verify the source URL and
   provenance warning. Verify indexing reaches Indexed.
4. Add the same item to a second test Space. Remove it from the first and
   verify the second retains content; re-add it and confirm reuse. Separately
   try a pasted note, public social post/profile, a small PDF and an image
   with readable text. Test the retry controls on a dedicated failed fixture.
5. Verify retrieval/evidence citations with the scoped MCP bearer flow in
   [docs/mcp-retrieval.md](docs/mcp-retrieval.md). Use a client that supports
   a custom Authorization header; native OAuth-only connectors remain
   outside the verified integration.

Before development rollout, review the uncommitted branch changes and
migration ledger, approve manual acceptance, decide the scope of the two
outstanding provenance protections, and provision development-specific
dispatcher, processor, derivation and broker identities, mTLS pins, separate
storage credentials, event listener configuration, and OpenRouter/AnyAPI
secrets. Apply the tested migrations in order on development only after
approval, smoke-test the existing legacy/import/sync workflows, and keep
scoped rollout disabled until the required security and provenance decisions
are resolved. Production remains untouched.
