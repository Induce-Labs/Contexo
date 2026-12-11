# Contexo --- Phase 2 TODO

**Phase:** Phase 2 --- Connected Context\
**Status:** Selection/import implemented; awaiting Picker setup and OAuth migration before end-to-end verification\
**Scope:** Connected providers, selective import/sync, provider content
search, Recents rules, and Phase 2 security/data work. Confirm
provider-specific capabilities before implementation.

## 1. Phase 2 planning and provider research

-   [x] Review Phase 1 implementation and confirm its APIs/schema are
    ready for Phase 2.
-   [x] Research current API capabilities and limitations for the first
    release providers: Google Drive and OneDrive.
-   [x] Record Notion and Dropbox as deferred providers; revisit them
    only in a later prioritization decision.
-   [x] Compare provider OAuth scopes, folder/file selection
    capabilities, stable resource IDs, export/download APIs, change
    detection, deletion detection, quotas, and rate limits.
-   [x] Decide initial provider order: Google Drive and OneDrive first.
-   [x] Document each provider's supported content types and extraction
    limitations.
-   [x] Decide whether sync selection can be edited after initial setup.
-   [x] Decide what happens to imported content when a user removes a
    folder/file from the sync selection.
-   [x] Decide whether provider folder structure is mirrored into
    Contexo or used only as a sync scope.
-   [x] Decide how users can delete a synced item from Contexo without
    deleting the source item.
-   [x] Define retention behavior if provider access is revoked outside
    Contexo.
-   [x] Document and confirm the remaining Phase 2 product decisions
    before implementing affected behavior. Research and recommendations:
    `docs/phase2-provider-research.md`.

## 2. Connections page and account lifecycle

-   [x] Replace the Phase 1 Connections placeholder with a functional
    Connections page.
-   [x] Add provider cards for Google Drive and OneDrive. Keep Notion
    and Dropbox out of the initial release UI until separately approved.
-   [x] Show connection status: Not connected, Connected, Needs
    attention.
-   [x] Add Connect, Manage, Reconnect, and Disconnect actions as
    appropriate.
-   [x] Implement provider OAuth/authorization flows through the
    backend-supported architecture.
-   [x] Validate OAuth state and redirect handling; use least-privilege
    scopes.
-   [x] Store provider account identity and connection status.
-   [x] Support multiple accounts per provider only if explicitly
    approved; otherwise document the one-account behavior.
-   [x] Show sync status and last successful sync where available.
-   [x] Provide clear user-facing messages for authorization,
    connection, and provider errors.
-   [x] Keep the page visually simple and consistent with the existing
    Contexo dashboard.

## 3. Folder/file selection and initial import

-   [x] Build provider resource selection: OneDrive browser for folders/files and Google Picker for individual files.
-   [x] Allow users to select OneDrive folders/files and individual Google Drive files; Google folder sync is deferred under `drive.file`.
-   [x] Clearly show the selected sync scope before confirmation.
-   [x] Enforce selected scope on the backend; do not rely only on
    frontend selection.
-   [x] Import only selected content.
-   [x] Map supported imported content to Contexo's existing content
    categories.
-   [x] Preserve provider name, account, source URL, source resource ID,
    and relevant metadata.
-   [x] Deduplicate imports using stable provider/account/resource
    identity.
-   [x] Create or update the existing Contexo item rather than creating
    duplicates.
-   [x] Show initial import progress and completion/failure states.
-   [x] Handle unsupported files and partial import failures gracefully.
-   [x] Add explicitly imported items to Recents according to the
    confirmed Recents rules.

## 4. Sync engine

### 4.1 Incremental sync

-   [ ] Design provider-specific sync adapters behind a shared backend
    interface.
-   [ ] Implement initial sync and incremental sync for each approved
    provider.
-   [ ] Use provider change notifications where appropriate and
    reliable; otherwise implement documented polling.
-   [ ] Persist provider cursors/checkpoints so sync can resume safely.
-   [ ] Detect newly added items within the selected scope.
-   [ ] Detect changed items and update the existing Contexo item.
-   [ ] Re-extract and re-index changed content.
-   [ ] Prevent duplicate imports during retries or repeated provider
    events.
-   [ ] Ensure background sync does not create new Recents entries or
    reorder Recents.
-   [ ] Add bounded retries with exponential backoff for transient
    failures.
-   [ ] Respect provider quotas and rate limits.
-   [ ] Record safe operational sync status without logging private
    content or tokens.

### 4.2 Source changes and deletions

-   [ ] Detect source edits where provider APIs support change
    detection.
-   [ ] Update the existing synced Contexo item when the source changes.
-   [ ] Detect source deletions where provider APIs make them reliably
    detectable.
-   [ ] Remove the corresponding synced item from Contexo when source
    deletion is confirmed, according to the PRD.
-   [ ] Avoid deleting content when the provider signal is ambiguous
    (e.g. permission loss or temporary unavailability).
-   [ ] Distinguish source deletion from provider disconnection.
-   [ ] Document provider-specific deletion limitations.

### 4.3 Disconnect and reconnect

-   [ ] Implement provider disconnect.
-   [ ] Stop and cancel future sync jobs for the disconnected account.
-   [ ] Revoke provider authorization where supported/appropriate.
-   [ ] Preserve already-synced content in Contexo.
-   [ ] Mark retained content as no longer actively synced where needed.
-   [ ] Support reconnecting and reauthorizing an expired/revoked
    connection.
-   [ ] Confirm retained content remains organized and searchable after
    disconnect.

## 5. Recents --- confirmed behavior

-   [ ] Ensure manually saved items from the browser extension appear in
    Recents.
-   [ ] Ensure files uploaded directly to Contexo appear in Recents.
-   [ ] Ensure items explicitly imported by the user appear in Recents.
-   [ ] Sort Recents newest-first based on the user's save/import action
    time.
-   [ ] Ensure background synchronization does not continuously reorder
    Recents.
-   [ ] Ensure changes to synced files update the existing item and do
    not create a new recent entry.
-   [ ] Ensure Recents references existing items and does not create
    duplicate storage records.
-   [ ] Display basic category/source and saved-time metadata.
-   [ ] Keep item actions consistent with the existing library: open
    source/file and organize into folders where supported.

## 6. Search and indexing for connected content

-   [ ] Extend Contexo search to include supported synced provider
    content.
-   [ ] Index imported titles, provider/source names, metadata, and
    extracted content where available.
-   [ ] Restrict search to the authenticated user's authorized content.
-   [ ] Re-index content when a provider item changes.
-   [ ] Update/remove search entries when a source deletion is confirmed
    and processed.
-   [ ] Handle unsupported formats and extraction failures without
    losing the imported item.
-   [ ] Surface indexing status or delay where useful.
-   [ ] Validate search quality and performance using representative
    synced data.
-   [ ] Use the existing PostgreSQL full-text search foundation unless a
    separately reviewed decision changes it.

## 7. Database and backend changes

-   [ ] Review the Phase 1 schema and identify required Phase 2
    extensions.
-   [ ] Add version-controlled migrations for provider
    connections/accounts.
-   [ ] Add tables/relations for provider resources and source identity.
-   [ ] Add tables/relations for selected sync scopes.
-   [ ] Add sync cursor/checkpoint and sync-job/status persistence.
-   [ ] Add last-sync, error, and connection lifecycle fields.
-   [ ] Add item-to-provider-resource mapping with uniqueness
    constraints to prevent duplicate imports.
-   [ ] Use relational tables for ownership and relationships; use JSONB
    only for flexible provider-specific metadata.
-   [ ] Add indexes for provider/account/resource identity and common
    sync queries.
-   [ ] Document schema changes and data lifecycle.
-   [ ] Verify migrations and rollback/recovery procedure.

## 8. Security and authorization

-   [ ] Route provider connect, browse, select, import, sync, manage,
    and disconnect operations through FastAPI.
-   [ ] Derive the user identity from the verified Contexo
    session/token.
-   [ ] Enforce ownership of provider accounts, selected scopes, sync
    jobs, imported items, and logs.
-   [ ] Test cross-user access attempts for every provider-related
    resource.
-   [ ] Store provider access/refresh tokens server-side only.
-   [ ] Encrypt provider tokens at rest using the chosen secure
    secret/storage mechanism.
-   [ ] Never expose tokens, OAuth client secrets, database credentials,
    or privileged keys to the web frontend or extension.
-   [ ] Keep Google Drive authorization separate from Google sign-in.
-   [ ] Request only scopes required for selected content and sync.
-   [ ] Redact tokens, authorization codes, cookies, and private content
    from logs, traces, and error reporting.
-   [ ] Implement token expiry, revocation, reauthorization, and
    disconnect handling.
-   [ ] Apply RLS only as defense-in-depth if the database role and
    trusted request identity strategy enforce it; retain FastAPI
    authorization.
-   [ ] Review provider data retention and deletion behavior.
-   [ ] Document provider credentials, secret rotation, and incident
    response.

## 9. MCP / agent integration evaluation (not a release blocker)

-   [ ] Evaluate MCP servers for providers that offer a trusted,
    suitable server.
-   [ ] Compare MCP-based on-demand retrieval/actions with native
    provider APIs.
-   [ ] Keep native APIs as the default for selective sync, stable
    source identity, incremental updates, and deletion handling.
-   [ ] Do not assume ChatGPT's internal plugins/connectors can be
    installed directly in Contexo.
-   [ ] If MCP is adopted, review operator trust, auth, tool
    permissions, data handling, and user-level authorization.
-   [ ] Document recommendation; implement only if separately approved
    for Phase 2.

## 10. Testing

-   [ ] Test connect, authorization, reconnect, and disconnect for each
    approved provider.
-   [ ] Test folder/file selection and backend enforcement of selected
    scope.
-   [ ] Test initial import, deduplication, and partial failures.
-   [ ] Test new source items and incremental updates.
-   [ ] Test source deletion and ambiguous deletion/permission-loss
    cases.
-   [ ] Test rate limits, expired tokens, revoked access, network
    failures, and retry behavior.
-   [ ] Test disconnect stops future sync and preserves imported
    content.
-   [ ] Test synced content remains searchable after disconnect.
-   [ ] Test background sync does not reorder Recents.
-   [ ] Test explicit user import does appear in Recents.
-   [ ] Test cross-user authorization and token/log redaction.
-   [ ] Test provider-specific extraction and unsupported file behavior.

## 11. Documentation and release readiness

-   [ ] Update root `docs/` with Phase 2 architecture and data flow.
-   [ ] Document provider setup, OAuth configuration, required scopes,
    and callback URLs.
-   [ ] Document each provider's capabilities and limitations.
-   [ ] Document sync lifecycle, selection behavior, update/deletion
    behavior, and disconnect retention.
-   [ ] Document new schema, migrations, and indexes.
-   [ ] Document API endpoints/contracts and sync job behavior.
-   [ ] Document error states, reconnect steps, and troubleshooting.
-   [ ] Update feature documentation alongside implementation.
-   [ ] Verify every Phase 2 PRD requirement against implemented
    behavior.
-   [ ] Complete security, authorization, data-retention, and release
    checks before marking Phase 2 complete.
