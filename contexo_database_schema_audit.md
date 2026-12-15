# Contexo --- Database Schema Audit & Refactoring

Act as a **Senior Database Architect and PostgreSQL Engineer**. Your
task is to audit and refactor the existing Contexo database schema into
a clean, scalable, maintainable architecture.

This is a foundational database refactoring exercise. Do not rush into
implementation. First understand the existing system, identify
overlapping responsibilities, and design the correct data model.

## 1. Product Context

Contexo is a personal context and knowledge management platform.

Users can:

-   Save webpages, LinkedIn posts, X posts, images, screenshots, PDFs,
    and other content.
-   Upload documents and extract their contents.
-   Scrape and enrich webpages and social media content.
-   Organize saved content into Collection categories.
-   Create independent Spaces to group relevant items.
-   Add one item to multiple Spaces without duplicating the original
    item.
-   Connect external providers such as Google Drive and Notion and sync
    their content.
-   Eventually expose their knowledge base to external AI models through
    MCP.

### Important product decisions

**Collection**

-   Collection is the user's central repository of saved items.
-   Items belong to the user's Collection.
-   Items can be organized into categories and folders.
-   Collection is not the same as a Space.

**Spaces**

-   Spaces have a name and description.
-   A Space starts empty.
-   Users add existing Collection items to Spaces.
-   One item can belong to multiple Spaces.
-   Adding an item to a Space must not duplicate its original content.
-   Removing an item from a Space only removes the association.
-   Removing an item from a Space must NOT delete its extracted content,
    original item, or reusable enrichment.
-   Users can save new items directly into a Space.
-   Spaces can eventually act as isolated context scopes for AI agents
    and MCP clients.

**Extraction and enrichment**

-   Saving an item to Collection should perform lightweight capture and
    metadata extraction.
-   Expensive extraction and enrichment should happen when an item is
    added to a Space.
-   If extraction already exists, reuse it rather than processing the
    same content again.
-   If the same item belongs to multiple Spaces, reuse its extraction
    and enrichment wherever possible.
-   Space-specific analysis or enrichment should be stored separately
    from globally reusable extraction.

**Future architecture**

-   Neon PostgreSQL is the primary database.
-   FastAPI is the backend.
-   FastMCP will expose the knowledge base to Claude, GPT, Gemini, and
    other MCP clients.
-   Future retrieval will use PostgreSQL full-text search, pgvector,
    hybrid retrieval, ranking, and potentially memory orchestration.

Do not implement the MCP server or retrieval pipeline as part of this
task.

------------------------------------------------------------------------

## 2. Current Database --- Audit Before Changing Anything

The current schema includes the following visible tables.

### Content and extraction

-   `saved_items`
-   `item_extractions`
-   `item_extraction_jobs`
-   `item_extraction_items`
-   `space_item_extractions`
-   `document_extraction_results`
-   `anyapi_requests`
-   `uploaded_assets`
-   `notion_imported_pages`

### Collection and organization

-   `categories`
-   `folders`
-   `folder_items`
-   `spaces`
-   `space_items`
-   `space_folders`

### Connected accounts and synchronization

-   `connected_accounts`
-   `connected_account_secrets`
-   `sync_states`
-   `sync_selections`
-   `provider_sync_roots`
-   `provider_synced_items`
-   `provider_sync_jobs`
-   `import_jobs`
-   `imported_folders`
-   `imported_folder_items`

### Other visible tables

-   `profiles`
-   `provider_oauth_states`
-   `notion_oauth_states`
-   `notion_webhook_secret`
-   `schema_migrations`

These names come from screenshots of the current database diagram. They
are not a complete schema specification.

**You MUST inspect the actual database schema, migrations, constraints,
indexes, triggers, functions, RLS policies, and application code before
proposing changes.**

Do not assume that the visible table names or columns are complete.

### Audit the following

1.  All existing tables and columns.
2.  Primary keys and foreign keys.
3.  Unique constraints.
4.  Missing foreign keys and indexes.
5.  Duplicate or overlapping data.
6.  Tables with unclear responsibilities.
7.  JSONB usage.
8.  Nullable columns and default values.
9.  Cascade deletion behaviour.
10. RLS policies and authorization logic.
11. Application queries and ORM models referencing these tables.
12. Background jobs and integration workflows relying on these tables.

Identify unused tables, duplicated fields, redundant relationships, and
inconsistent naming.

Do not delete or merge a table simply because its name appears similar
to another table.

------------------------------------------------------------------------

## 3. Design a Clean Target Data Architecture

Design a normalized, modular PostgreSQL schema.

The schema should have clearly separated domains.

### A. Identity and ownership

Responsible for users and account ownership.

Review:

-   `profiles`
-   Existing user references
-   Ownership relationships

Every user's private content must be properly isolated.

### B. Collection and content

Design a clear canonical content model.

A saved item should represent the original content saved by a user.

It should support:

-   Webpages
-   Social media posts
-   Images and screenshots
-   PDFs
-   Documents
-   Text
-   Uploaded files
-   External provider content

Review whether `saved_items` should remain the canonical item table.

Keep stable, frequently queried properties in relational columns, such
as:

-   ID
-   User ID
-   Content type
-   Title
-   Source URL
-   Source domain
-   Source/provider
-   Created timestamp
-   Updated timestamp

Use JSONB for flexible provider-specific metadata rather than placing
every attribute into JSONB.

Do not store multiple copies of the same underlying content
unnecessarily.

### C. Categories and folders

Keep Collection organization separate from Spaces.

Clearly define:

-   System categories
-   User-created folders, if supported by the existing product
-   Parent-child folder relationships
-   Item-folder associations
-   Category-folder relationships

Preserve the existing product behaviour for organizing items.

### D. Spaces

Spaces must be first-class entities.

A Space should support:

-   ID
-   User ID
-   Name
-   Description
-   Created timestamp
-   Updated timestamp

Use a proper many-to-many relationship between Spaces and saved items.

The relationship should support:

-   Adding an item to a Space.
-   Removing an item from a Space.
-   Adding the same item to multiple Spaces.
-   Keeping the item in Collection when removed from a Space.
-   Preserving extracted content independently of Space membership.

Review `spaces`, `space_items`, and `space_folders`.

Avoid storing duplicated item content in Space-specific tables.

External folders and imported folder relationships must remain distinct
from Space membership.

### E. Content extraction and document versions

This is a particularly important area.

Currently, extraction-related information appears distributed across:

-   `item_extractions`
-   `item_extraction_jobs`
-   `item_extraction_items`
-   `space_item_extractions`
-   `document_extraction_results`
-   `anyapi_requests`

Design a clear separation between:

1.  Original saved item.
2.  Uploaded asset or original file reference.
3.  Extracted content.
4.  Extraction version.
5.  Extraction processing job.
6.  Extraction result and provider-specific response.
7.  Space-specific enrichment.

Determine whether these existing tables can be consolidated or should
remain separate.

Do not create a new extraction architecture without understanding the
current implementation.

The desired model should support:

-   Multiple extraction methods.
-   Retry and failure handling.
-   Extraction status.
-   Provider and model metadata.
-   Content hashes.
-   Version tracking.
-   Reusing completed extraction results.
-   Incremental reprocessing.
-   Preserving historical extraction records where appropriate.

A processing job and its extracted result should not be confused with
one another.

### F. Connected accounts and integrations

Preserve existing integration functionality.

Audit the relationships between:

-   Connected accounts
-   Encrypted credentials
-   Sync selections
-   Sync roots
-   Synced items
-   Imported folders
-   Imported folder items
-   Sync states
-   Import jobs
-   Provider sync jobs

Clearly distinguish:

-   External provider identity.
-   External folder identity.
-   External file/item identity.
-   Local Contexo item identity.
-   Sync state and version.
-   Import history.

Do not break existing provider sync or OAuth functionality.

Credentials and tokens must remain encrypted and must never be exposed
to clients or MCP tools.

### G. Future indexing readiness

We will implement chunking, embeddings, vector search, and retrieval
indexing in a later phase.

For now, design the core content and extraction schema so it can support
these capabilities cleanly.

Do not implement the actual chunking, embeddings, vector indexes, HNSW,
or retrieval pipeline in this refactoring task.

Do not add speculative tables without a clear requirement.

------------------------------------------------------------------------

## 4. Important Database Design Principles

Follow these principles:

1.  PostgreSQL relational design should be the foundation.
2.  Avoid unnecessary duplication.
3.  Use foreign keys and proper referential integrity.
4.  Use composite unique constraints for many-to-many relationships.
5.  Add indexes based on actual access patterns.
6.  Use JSONB only where flexibility is genuinely needed.
7.  Keep ownership and authorization explicit.
8.  Use consistent naming conventions.
9.  Add appropriate `created_at` and `updated_at` timestamps.
10. Use transactions for multi-table operations.
11. Define explicit cascade and restrict behaviour.
12. Design for multi-user isolation.
13. Avoid creating separate tables per user or Space.
14. Preserve integration and sync history where needed.
15. Keep the schema maintainable as the number of users, saved items,
    and Spaces grows.

Do not over-engineer for hypothetical scale.

------------------------------------------------------------------------

## 5. Security and RLS

Audit existing RLS policies and database permissions.

Every user-owned entity must enforce ownership.

Verify:

-   A user cannot read another user's items.
-   A user cannot read another user's Spaces.
-   A user cannot add another user's item to their Space.
-   A user cannot access another user's imported content.
-   Connected account credentials are protected.
-   Background processing has appropriate service-level permissions.

Ensure that ownership checks are not dependent only on frontend
filtering.

Do not weaken existing security policies during refactoring.

------------------------------------------------------------------------

## 6. Migration and Data Preservation

This is a live database with existing user data.

**Data preservation is mandatory.**

Before making changes:

1.  Inspect existing migration tooling.
2.  Identify all dependencies on current tables.
3.  Determine the data migration required.
4.  Identify potentially destructive changes.
5.  Create a migration plan.
6.  Define rollback considerations.

Prefer additive, backward-compatible migrations.

Do not drop, rename, truncate, or overwrite existing tables or columns
until their data has been safely migrated and the application has been
updated.

Do not execute destructive SQL automatically.

If any change risks data loss, explain the risk and request approval
first.

The migration must preserve:

-   Saved items.
-   Space membership.
-   Collection organization.
-   Uploaded asset references.
-   Extracted content.
-   Extraction history where required.
-   Connected accounts.
-   External sync mappings.
-   Imported folder structures.
-   OAuth and sync functionality.

Do not fabricate missing data or silently discard records.

------------------------------------------------------------------------

## 7. Documentation Requirements

Maintain the root `docs/` directory.

Create or update:

-   `docs/database/current-schema-audit.md`
-   `docs/database/target-schema.md`
-   `docs/database/entity-relationships.md`
-   `docs/database/migration-plan.md`
-   `docs/database/data-integrity.md`

Include an ER diagram using Mermaid.

The documentation should explain:

-   Each table's responsibility.
-   Relationships between entities.
-   Which tables are canonical sources of truth.
-   Where extraction results live.
-   How Collection differs from Spaces.
-   How integrations map external resources to local content.
-   How future indexing can attach to the content model.

Update README and relevant setup documentation when implementation
changes affect the project.

------------------------------------------------------------------------

## 8. Execution Workflow

Work in the following order.

### Phase 1 --- Audit

Inspect the entire repository and actual database schema.

Produce:

-   Existing schema inventory.
-   Table responsibility analysis.
-   Relationship analysis.
-   Duplicate and overlapping table analysis.
-   Missing constraints and indexes.
-   Security issues.
-   Application dependencies.

Do not modify the database during this phase.

### Phase 2 --- Proposed architecture

Produce a target schema design.

For every existing table, classify it as:

-   KEEP
-   MODIFY
-   MERGE
-   SPLIT
-   REPLACE
-   DEPRECATE

Explain the reason for each decision.

Provide:

-   Proposed tables and columns.
-   Primary and foreign keys.
-   Unique constraints.
-   Index strategy.
-   Cascade behaviour.
-   Entity relationship diagram.
-   Data migration mapping from old tables to new tables.

Do not start migrations until this design has been reviewed.

### Phase 3 --- Implementation

After the target design is approved:

-   Implement versioned database migrations.
-   Update backend models and schemas.
-   Update affected services and queries.
-   Update background jobs.
-   Update integration and sync code.
-   Update RLS policies.
-   Preserve backward compatibility where necessary.
-   Add tests for the migrated functionality.

### Phase 4 --- Verification

Verify:

-   All existing data is preserved.
-   No orphaned records exist.
-   Foreign keys are valid.
-   Unique constraints work.
-   Collection behaviour is unchanged.
-   Items can belong to multiple Spaces.
-   Removing Space membership does not delete the original item.
-   Extraction results are reusable across Spaces.
-   Existing upload functionality works.
-   Existing Notion and provider sync functionality works.
-   User data isolation remains intact.

Run relevant application and migration tests.

Report any unresolved issues rather than assuming success.

------------------------------------------------------------------------

## 9. Final Deliverables

At completion, provide:

1.  Current schema audit.
2.  Identified architectural problems.
3.  Proposed target schema.
4.  Before-and-after ER diagrams.
5.  Table-by-table migration mapping.
6.  Database migration files.
7.  Updated backend models and services.
8.  RLS and security changes.
9.  Data integrity and regression test results.
10. Updated documentation.
11. Remaining technical decisions and risks.

### Final instruction

Think like a senior database architect.

Do not blindly follow the existing schema.

Do not blindly replace it either.

Understand what the current application does, identify the correct
boundaries between entities, and build a clean relational foundation for
Contexo's future knowledge indexing, retrieval, memory, and MCP
architecture.

**The priority is correctness, clarity, data integrity, and a
maintainable foundation---not simply reducing the number of tables.**
