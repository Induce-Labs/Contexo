# Contexo --- Execute Database Refactoring

Act as a Senior PostgreSQL Database Architect and Backend Engineer.

Your task is to refactor the existing Contexo database into a clean,
maintainable architecture that is ready for our upcoming document
ingestion, chunking, indexing, retrieval and MCP implementation.

**Do not spend more time producing architecture proposals. Inspect the
existing implementation, make sensible engineering decisions and execute
the refactoring.**

The priority is to simplify the database, eliminate unnecessary
duplication, preserve existing functionality and establish a reliable
foundation for future AI retrieval.

## 1. Understand the Existing Project

Before making changes, inspect:

-   Existing Neon PostgreSQL database.
-   Current database schema and migration history.
-   `docs/database/` audit and Phase 2 architecture documents.
-   Backend models, services, repositories and SQL queries.
-   Existing extraction and document processing workflows.
-   Collection, Spaces and folder functionality.
-   Google Drive, Notion and other integration/sync functionality.
-   Existing RLS policies and authorization implementation.

Use the existing Phase 2 proposal as architectural guidance, but do not
blindly introduce every proposed table.

Make pragmatic decisions based on the actual application.

## 2. Refactor the Database into Clear Domains

Organize the schema around these responsibilities.

### A. Users and ownership

-   Establish a consistent internal user identity.
-   Maintain the mapping to Neon Auth users.
-   Ensure every user-owned resource has explicit ownership.
-   Implement proper database-level tenant isolation using RLS.
-   Ensure FastAPI and background workers use appropriate database
    roles.

### B. Collection and saved content

Keep `saved_items` as the canonical identity of saved content.

Support:

-   Webpages.
-   Social media posts.
-   Images and screenshots.
-   PDFs.
-   Documents.
-   Uploaded files.
-   External provider content.

Keep stable, frequently queried fields in relational columns.

Use JSONB for flexible provider-specific metadata.

Avoid duplicating the same content across multiple tables.

### C. Folders and categories

Keep Collection organization independent of Spaces.

Maintain clear relationships between:

-   Categories.
-   Folders.
-   Saved items.
-   Folder-item associations.
-   Parent-child folders.

Remove confusing or redundant relationships where appropriate.

### D. Spaces

Spaces are independent knowledge contexts, not ordinary folders.

Maintain:

-   `spaces`
-   `space_items`
-   Space-specific enrichment and extraction selection where needed.

An item can belong to multiple Spaces.

Adding an item to a Space must not duplicate its original content or
globally reusable extraction.

Removing an item from a Space must not delete the original Collection
item or its reusable extraction.

Support following the latest successful extraction and pinning a
particular extraction result when required.

### E. Content versions and uploaded assets

Introduce a clean content version model.

Every content version should identify the exact source input used for
extraction.

Support:

-   Immutable content versions.
-   Source URLs and provider versions.
-   Uploaded asset references.
-   Original file/object storage references.
-   Content hashes and fingerprints.
-   MIME types and content types.
-   Input manifests and provenance.

Do not claim that a URL alone proves the exact bytes processed by an
external provider.

### F. Extraction architecture

Simplify the existing extraction tables into a clearly defined
lifecycle.

Separate:

1.  Extraction identity and reusable processing configuration.
2.  Exact item/content-version input bindings.
3.  Extraction jobs.
4.  Individual execution attempts and retries.
5.  Immutable extraction results.
6.  Space-specific enrichment and analysis.
7.  Provider request/response evidence.

Every extraction job must identify its exact input.

Every extraction result must be traceable to the input version and
execution that produced it.

Implement safe extraction reuse based on:

-   Owner identity.
-   Exact input fingerprint.
-   Extraction type.
-   Recipe/configuration version.
-   Relevant provider/model version.

Never reuse unverified extraction results.

Preserve the last successful extraction when a refresh fails.

Allow provider-unverified extraction as a restricted fallback. Mark it
clearly, disable reuse and expose its provenance to downstream
consumers.

Do not duplicate globally reusable extraction payloads in Space-specific
tables.

### G. Integrations and synchronization

Preserve existing working integrations.

Clean up confusing relationships between:

-   Connected accounts.
-   Encrypted credentials.
-   Sync selections.
-   Sync roots.
-   External resource mappings.
-   Imported folders.
-   Imported items.
-   Sync jobs and states.

Do not merge the legacy and newer sync implementations unless their
functionality is demonstrably equivalent.

Do not break existing OAuth, Google Drive, Notion or provider
synchronization workflows.

## 3. Prepare the Database for AI Ingestion and Retrieval

The database must be ready for our next development phase.

### Content ingestion

The pipeline should support:

-   URL scraping.
-   Social media extraction.
-   PDF extraction.
-   DOC/DOCX extraction.
-   Text extraction.
-   Image OCR.
-   Uploaded files.
-   External provider content.

### Future indexing model

Prepare clean relationships for these future entities.

**Content chunks** - Associated content version and extraction result. -
Chunk index and text. - Token count. - Page number or source locator. -
Heading/section metadata. - Content hash. - Creation timestamp.

**Chunk embeddings** - Chunk reference. - Embedding model and version. -
Vector representation. - Embedding dimensions. - Generation timestamp.

**Search documents** - Content/extraction reference. - Searchable
text. - PostgreSQL full-text search representation. - Indexing status
and version.

Use PostgreSQL and pgvector as the initial retrieval foundation.

Do not introduce a separate vector database without a demonstrated need.

You may create the chunking and indexing tables now if their
relationships are properly established and their implementation is
straightforward. Otherwise, keep them as a clearly documented next
migration.

Do not implement embedding generation, chunking workers, retrieval
algorithms or MCP tools in this task.

### Important retrieval requirements

The schema must support:

-   Filtering by user.
-   Filtering by Space.
-   Filtering by content type.
-   Filtering by source/provider.
-   Filtering by content version.
-   Retrieving source provenance.
-   Hybrid keyword and vector retrieval.
-   Updating and deleting indexed content.
-   Re-indexing when extraction results change.
-   Preventing retrieval across users or unauthorized Spaces.

## 4. MCP Readiness

We will use FastMCP to expose Contexo's knowledge base to GPT, Claude,
Gemini and other MCP clients.

Prepare the database so MCP can efficiently support:

-   Space discovery.
-   Space-scoped context search.
-   Retrieving individual saved items.
-   Retrieving document content.
-   Retrieving relevant chunks.
-   Retrieving source metadata and provenance.
-   Access-controlled context retrieval.

MCP should access the backend retrieval service, not query the database
directly.

Do not implement the MCP server now.

## 5. Database Engineering Requirements

Follow these rules:

-   Use proper foreign keys.
-   Use composite unique constraints where appropriate.
-   Use indexes based on actual query patterns.
-   Keep frequently queried fields relational.
-   Use JSONB selectively.
-   Avoid unnecessary tables and duplicated columns.
-   Define explicit cascade and deletion behavior.
-   Maintain immutable historical records where provenance requires
    them.
-   Use transactions for multi-table operations.
-   Ensure multi-user isolation.
-   Keep the schema understandable and maintainable.

Do not over-engineer.

Do not introduce abstractions that add complexity without solving a real
problem.

## 6. Migration Safety --- Important

The migration investigation recovered migrations 029 and 030 and
identified migration 031 in a newer GitHub commit.

The historical migration ledger has no checksums, and the exact executed
SQL bytes cannot necessarily be proven.

Use the actual Neon development schema as the starting point for forward
migrations.

Do not pretend historical provenance has been proven when it has not.

Important migration constraints:

-   Do not rerun migration 020. Its intended constraint is already
    represented by the newer schema, and rerunning it could replace the
    newer constraint that permits document and image extractions.
-   Do not blindly replay migrations 029--031.
-   Preserve existing data and relationships.
-   Do not reset the migration ledger.
-   Do not fabricate historical migration checksums.
-   Reconcile the local checkout with the newer migration 031 commit.
-   Document any remaining historical uncertainty.

Create new, versioned, forward-only migrations for the refactoring.

Before applying migrations:

-   Verify the actual current schema.
-   Check existing data and dependencies.
-   Take or verify a recoverable database backup.
-   Test migrations against a development database or isolated branch.
-   Verify rollback or forward-recovery procedures.

Never silently drop existing data.

## 7. Execute the Refactoring

Work pragmatically.

1.  Inspect the current implementation.
2.  Finalize the target schema using the existing Phase 2 proposal.
3.  Implement the necessary migrations.
4.  Update backend models and database queries.
5.  Update extraction and upload workflows.
6.  Update Space and Collection functionality.
7.  Update integrations and synchronization code.
8.  Implement and test RLS policies.
9.  Update documentation.
10. Run regression and data-integrity tests.

Do not spend time rewriting already-working application code that does
not need to change.

Do not stop for approval on routine, reversible implementation
decisions.

However, if a change requires irreversible deletion, risks existing user
data, or requires credentials/permissions you do not have, stop and
clearly explain the blocker rather than proceeding unsafely.

## 8. Testing and Verification

Verify:

-   Existing saved items remain accessible.
-   Collection categories and folders work.
-   An item can belong to multiple Spaces.
-   Removing an item from a Space does not delete it.
-   Extraction results can be reused safely.
-   Failed refreshes do not destroy previous successful results.
-   Content versions retain their provenance.
-   Uploaded assets remain accessible.
-   Google Drive and Notion sync continue working.
-   OAuth and connected-account functionality remain intact.
-   Users cannot access another user's content.
-   Users cannot retrieve content from unauthorized Spaces.
-   Existing backend tests pass.
-   Database migrations apply successfully.

Provide a clear report of any failed tests or unresolved issues.

## 9. Documentation

Update the root `docs/database/` documentation to reflect the actual
implemented schema.

Maintain:

-   Current schema inventory.
-   Final ER diagram.
-   Migration history and reconciliation status.
-   Table responsibilities.
-   Extraction lifecycle.
-   Content version and provenance model.
-   Space relationships.
-   RLS and ownership strategy.
-   Future chunking and indexing architecture.

Update README and setup documentation where necessary.

## Final Objective

I want a clean Contexo database that:

1.  Has clear ownership and relationships.
2.  Avoids duplicated extraction data.
3.  Keeps Collection and Spaces separate.
4.  Supports reusable extraction and immutable content versions.
5.  Preserves existing integrations and user data.
6.  Is ready for document ingestion, chunking, indexing and hybrid
    retrieval.
7.  Can power a secure MCP context layer for GPT, Claude and Gemini.

**Prioritize getting this implemented correctly and efficiently. Do not
turn this into another prolonged architecture-design exercise.**
