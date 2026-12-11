# Contexo --- Phase 2 Product Requirements Document

**Product:** Contexo\
**Phase:** Phase 2 --- Connected Context\
**Status:** Draft based on decisions captured so far\
**Audience:** Product, design, and engineering

## 1. Overview

Phase 2 extends Contexo from a personal content library into a connected
context workspace. Users can connect selected cloud and knowledge
sources, choose which folders or files Contexo may sync, keep imported
content up to date, and search across that content alongside items
already saved directly to Contexo.

Phase 2 also defines the agreed behaviour of **Recents** as a
user-activity view that is not reordered by background sync.

Phase 2 builds on the Phase 1 foundation: - Next.js web frontend -
FastAPI backend - Chrome extension built with React, TypeScript, Vite,
and CRXJS - Neon PostgreSQL - Neon Auth (Managed Better Auth) - Existing
server-side authorization and user data-isolation model - Existing
categories, folders, saved items, and search

This document defines Phase 2 scope. Provider-specific implementation
details must be verified against each provider's current API and
capabilities before implementation.

## 2. Goals

1.  Let users connect supported external accounts to Contexo.
2.  Let users choose specific folders and/or files to sync.
3.  Import only the content users selected.
4.  Keep imported content updated when its source changes, where the
    provider supports change detection.
5.  Preserve already-synced content when a provider is disconnected.
6.  Include supported synced content in Contexo search.
7.  Make Recents useful without allowing background sync to flood or
    reorder it.
8.  Keep provider credentials, tokens, and access decisions securely
    managed by the backend.

## 3. Non-goals

The following are not Phase 2 goals unless separately approved: -
Replacing Google Drive, Notion, Dropbox, or OneDrive as the user's
primary workspace. - Syncing an entire account without explicit user
selection. - Writing edits back to connected providers. - Building a
general-purpose workflow automation platform. - Implementing an
OpenAI/ChatGPT plugin marketplace inside Contexo. - Requiring an MCP
server for every provider integration. - Creating a new item in Recents
for every background sync event. - Building complex sync analytics or an
elaborate monitoring dashboard.

## 4. Phase 2 information architecture

The sidebar continues to contain: - **Categories** - **Recents** -
**Connections**

### 4.1 Connections page

Connections becomes a functional page in Phase 2.

Each provider card should display: - Provider name and icon - Connection
state (Not connected / Connected / Needs attention) - Primary action
(Connect / Manage / Reconnect) - Sync status and last successful sync
when available

The page should remain simple and consistent with the existing Contexo
dashboard. It is a connection-management workspace, not an analytics
dashboard.

### 4.2 Provider connection flow

For each supported provider: 1. User chooses Connect. 2. Contexo
redirects through the provider's authorization flow. 3. User grants the
requested permissions. 4. Contexo returns to the Connections page. 5.
User browses available folders/files and selects what to sync. 6.
Contexo imports the selected content and shows status.

The user must be able to manage or disconnect a connected account later.

### 4.3 Selecting content to sync

-   Users can select specific folders and/or individual files.
-   Contexo syncs only the selected content.
-   Users can review their current selection.
-   The ability to modify selections after initial setup must be
    supported in the product design; exact provider-specific selection
    behavior is to be confirmed during implementation.
-   The app must not silently expand a selection to unrelated content.

## 5. Supported providers

The initial Phase 2 release will support:

1.  Google Drive
2.  OneDrive

Notion and Dropbox are deferred candidates for a later release. Adding
them requires separate prioritization and provider capability review.

Provider implementation must be based on verified API capabilities,
scopes, quotas, change notifications or polling support, and file
export/download behavior.

A provider may have limitations around selecting nested folders,
detecting deletions, extracting content, or maintaining stable item
identity. These limitations must be documented rather than hidden.

## 6. Import and synchronization behaviour

### 6.1 Initial import

-   After the user selects folders/files, Contexo imports the selected
    content.
-   Imported content is represented in Contexo's existing content
    library and category system.
-   Contexo preserves the source provider, account, and source-item
    identity.
-   Supported content is extracted and indexed for search.
-   Import progress and failures are communicated clearly.

### 6.2 Incremental sync

For selected content: - Detect and import new items from selected
locations. - Detect source changes and update the existing Contexo
item. - Avoid creating duplicate Contexo items for the same provider
item. - Re-extract and re-index content when its searchable content
changes. - Show sync status and last successful sync where available.

Use provider change notifications where reliable and appropriate;
otherwise use a documented polling strategy. Do not promise real-time
sync unless the provider supports it and the implementation meets that
expectation.

### 6.3 Source deletion

-   If a selected source item is deleted and the provider makes the
    deletion detectable, remove the corresponding synced item from
    Contexo according to the agreed source-deletion behavior.
-   Keep this distinct from disconnecting a provider.
-   If a provider cannot reliably distinguish deletion from temporary
    unavailability or permission loss, do not delete content based on an
    ambiguous signal; surface the state for recovery or review.

### 6.4 Disconnect

When a user disconnects a provider: - Revoke or discard the provider
authorization as appropriate. - Stop future sync jobs for that
connection. - Do not delete content already synced into Contexo. -
Previously synced content remains available for organization and
search. - Mark the items as no longer actively synced, where the UI
needs to communicate that state.

### 6.5 Authorization expiry and errors

Handle: - Expired or revoked provider authorization - Provider rate
limits and quota limits - Network errors and transient failures -
Unsupported or inaccessible files - Partial import failures - Retryable
and non-retryable errors

Retries must be bounded and use backoff. Users should be able to
understand when reconnecting or taking another action is required.

## 7. Content organization and source identity

-   Imported content should use the existing Contexo category system.
-   Imported links/documents should retain provider and source
    information.
-   Provider-imported items should not be confused with manually
    captured items.
-   Store a stable provider item identifier and connection/account
    identifier to support deduplication and updates.
-   Keep one Contexo item for a provider item; updates should modify
    that existing item.
-   Where folder selection maps to Contexo folders, preserve
    source-folder relationships without creating duplicate content
    records.
-   Exact mapping between provider folders and Contexo folders remains
    an implementation decision and must be documented before building
    the sync UI.

## 8. Recents

Recents is a view of existing saved items, not a separate storage
location.

### 8.1 Recents eligibility

The following items appear in Recents: - Items manually saved through
the browser extension. - Items uploaded directly to Contexo. - Items
explicitly imported by the user.

### 8.2 Recents ordering

-   Recents is sorted newest-first based on the user's save/import
    action time.
-   Background synchronization must not continuously reorder Recents.
-   A background update to a synced item updates the existing item and
    does not create a new recent entry.
-   Explicitly importing an item by user action may create/update its
    recent activity timestamp according to the import action.

### 8.3 Recents item actions

Recents should support the existing basic item actions, where
applicable: - Open the original source or file. - View category/source
and saved time. - Add the item to a folder. - Remove a folder
association without deleting the item itself, where the existing folder
behavior supports it.

Do not introduce separate duplicate records just to display an item in
Recents.

## 9. Search and indexing

-   Extend the existing Contexo search to include supported content
    imported from connected providers.
-   Search item titles, provider/source names, metadata, and extracted
    content where available.
-   Restrict search results to content the authenticated user is
    authorized to access.
-   Index imported content after import.
-   Re-index existing content when the provider source changes.
-   Remove or update search entries when source deletion is detected and
    processed.
-   Communicate indexing delays or failures without losing the imported
    item.
-   Keep search implementation aligned with the existing PostgreSQL
    full-text search foundation unless a separately reviewed technical
    decision changes it.

## 10. Phase 2 data and backend requirements

Add or extend schema for: - Connected provider accounts - Provider
account identity and status - Selected folder/file sync scopes -
Provider resource identifiers and source metadata - Sync
cursors/checkpoints - Sync jobs and status - Last successful sync and
error state - Item-to-provider-resource mapping - Sync lifecycle state
(active, disconnected, source deleted, needs reauthorization, etc.)

Implementation principles: - Use relational tables for identities,
ownership, relationships, and sync state. - Use typed columns for
stable, frequently queried fields. - Use JSONB for flexible
provider-specific metadata only; do not put core relationships or
searchable content exclusively in JSONB. - Add constraints and indexes
for provider/account/resource identity and common sync queries. - Use
version-controlled database migrations. - Avoid storing duplicate
content records for the same provider resource.

## 11. Security and authorization

-   All provider connection, sync, import, and disconnect operations
    must go through FastAPI.
-   Enforce server-side authorization on every operation.
-   Derive the user identity from the verified Contexo session/token;
    never trust a user ID supplied by the client.
-   Each provider connection and imported resource must belong to the
    authenticated user.
-   Users must not access another user's provider accounts, tokens, sync
    selections, imported content, or sync logs.
-   Store provider access and refresh tokens server-side, encrypted at
    rest where supported by the chosen storage/deployment architecture.
-   Never expose provider refresh tokens, client secrets, database
    credentials, or privileged keys to the web frontend, extension,
    browser storage, or client-visible logs. Google Picker requires a
    short-lived `drive.file` access token in browser memory while Picker
    is open; do not persist it or send it to the Contexo API.
-   Request only the scopes required for selected-content access and
    sync.
-   Use separate provider authorization for Google Drive; Google sign-in
    must not automatically grant Drive access.
-   Redact tokens, authorization codes, cookies, and private content
    from logs and error reporting.
-   Apply provider revocation/disconnect and token
    rotation/re-authentication handling.
-   Use RLS only as defense-in-depth where the database connection and
    per-request identity strategy actually enforce policies; retain
    FastAPI authorization as the authoritative application boundary.

## 12. MCP and tool integration considerations

MCP may be evaluated as an additional on-demand retrieval/action
interface for compatible services. It is not a replacement for the Phase
2 sync engine.

-   Native provider APIs are the default path for controlled import,
    incremental sync, selection enforcement, source identity, and
    deletion/update handling.
-   MCP may be useful for future agent-driven, on-demand retrieval or
    actions.
-   Do not assume ChatGPT's internal plugins/connectors can be installed
    directly into Contexo.
-   Do not make MCP support a Phase 2 release blocker unless a separate
    product/architecture decision explicitly adds it.
-   If an MCP server is adopted, verify its operator, authentication
    model, tool permissions, data handling, and user-level authorization
    before connecting it.

## 13. Success criteria

Phase 2 is complete when: - Users can connect each provider approved for
the release. - Users can select OneDrive folders/files and individual
Google Drive files, and only that content is imported. - Initial import and incremental sync work reliably
for supported content. - Source changes update existing Contexo items
without duplication. - Detectable source deletions follow the documented
behavior. - Disconnecting stops future sync and preserves previously
synced content. - Synced content is searchable where extraction is
supported. - Recents follows the confirmed eligibility and ordering
rules. - Provider credentials remain server-side and cross-user access
tests pass. - Provider limitations, setup, sync behavior, and
troubleshooting are documented.

## 14. Decisions to confirm before implementation

The initial provider priority is decided: Google Drive and OneDrive are
the first Phase 2 providers; Notion and Dropbox are deferred. Selection
editing, deselection, folder organization, local deletion, revoked-access
retention, and one-account-per-provider defaults are recorded in
`docs/phase2-lifecycle-decisions.md`. Provider polling intervals and
notification support, retry/conflict handling, and MCP prioritization
remain open.

Provider research found Google Drive and OneDrive launch tradeoffs:
Google Drive v1 uses `drive.file` plus Google Picker and supports
individually selected files; folder selection is deferred to avoid
restricted `drive.readonly` access and its verification/security-assessment
requirements. Microsoft Graph's least-privileged delegated `Files.Read`
supports OneDrive personal and work/school accounts, but reads the signed-in
user's files broadly; selected-item enforcement therefore remains in the
Contexo backend. See `docs/phase2-provider-research.md` for the provider
capability review and proposed defaults.
