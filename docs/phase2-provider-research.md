# Phase 2 provider research

**Reviewed:** 2026-12-08  
**Initial providers:** Google Drive and OneDrive  
**Deferred:** Notion and Dropbox

This is an implementation-facing snapshot of official provider API behavior reviewed for Phase 2. Recheck current scopes, verification requirements, API version, quotas, and provider event coverage before production rollout.

## Phase 1 readiness

Phase 1 provides a usable base for Phase 2, but not a provider integration yet:

- FastAPI already derives identity from the authenticated request and has owner-scoped connection helpers and `/connections` routes.
- Migration `001_phase1_core_schema.sql` already defines `connected_accounts`, `connected_account_secrets`, `sync_selections`, and `sync_states`.
- `assert_sync_allowed` checks connection ownership, connected status, known provider, and selected external resource.
- Saved items and PostgreSQL search are already owner-scoped. The Recents API/UI and activity migrations are in place.
- Provider OAuth, provider resource browsing/import, durable sync jobs/cursors, and provider-resource-to-item identity are not implemented. Phase 2 needs additive schema and services for these.
- Token encryption helpers are ready for backend OAuth work. Deployment still needs a securely provisioned `PROVIDER_TOKEN_ENCRYPTION_KEY` before real tokens are stored.

## Google Drive

### Authorization and selection

- Google recommends the narrowest scope possible. `drive.file` is non-sensitive and is limited to files the user opens with the app or explicitly shares through an app/file picker. `drive.readonly` can read and download all Drive files and is a restricted scope; a public app requesting it needs restricted-scope verification, and storing/transmitting restricted-scope data requires a security assessment.
- Product decision for v1: keep `drive.file` and let users pick individual files only; Google Drive folder scopes are not offered. A picked folder does not reliably grant access to all descendants or future children under per-file access. Supporting that later would require a separate permission review; do not silently request broad Drive access.
- Drive authorization must remain separate from Contexo's Google sign-in.

### Resource browsing and content

- `files.list` supports `q` filters for folders/files and `'<folder-id>' in parents` returns direct children only. Recursive folder selection requires application-side traversal of each subfolder, including pagination and shared-drive flags where relevant.
- File IDs are the external identity key. Keep provider/account/file ID unique for idempotent imports.
- Blob content can be fetched with `files.get`/`alt=media`. Google Workspace files use `files.export` (or the documented download operation); check `capabilities.canDownload` first. Treat unsupported types and export failures as per-item errors rather than failing a whole folder.
- Suggested initial searchable formats: Google Docs exported to text/HTML, PDF and plain-text files using server-side extraction. Sheets, Slides, images, audio/video, shortcuts, and large/unsupported files need explicit format handling or should initially be metadata/source-link-only. Confirm extraction limits with the existing Contexo importer before promising these formats.

### Incremental changes and deletion ambiguity

- Drive's Changes API provides `getStartPageToken` and a paginated `changes.list` feed. Persist the new start token only after all pages and the corresponding sync work are safely handled. `changes.watch` notifications are wake-up signals; fetch the change feed for details.
- A `removed` change means the file was deleted **or access was lost**. That signal alone must not cause destructive deletion. Re-fetch/verify when possible; otherwise mark the source unavailable and retain the imported Contexo copy for user review.
- Folder descendants must be checked against the persisted selection before importing each discovered or changed file.

## OneDrive (Microsoft Graph)

### Authorization and selection

- Use delegated Microsoft Graph authorization so sync always operates on the signed-in user's drive. `Files.Read` is the least-privileged delegated permission documented for reading OneDrive items, for both personal Microsoft accounts and work/school accounts. It still grants broad read access to that signed-in user's files; `Files.Read.Selected` is preview/limited to Office file handlers and should not be used for direct Graph REST calls.
- Therefore v1 selection is enforced by Contexo: the backend imports only persisted user-selected file/folder scopes even though the provider token can read more of the user's drive. Ask only for delegated `Files.Read`, not write or application-wide permissions. Tenant policy may still require administrator consent in some work/school environments.
- Decide whether v1 supports both personal and work/school accounts. Graph documents both under delegated `Files.Read`, but notification behavior differs. Keep arbitrary SharePoint site/library discovery out of scope unless separately approved.

### Resource selection and content

- Graph `driveItem` IDs are stable when the user renames or moves an item. Persist `(connection, drive ID, item ID)` and track by IDs, never paths.
- A folder can be enumerated through `children`, but Microsoft recommends `delta` for initial hierarchy enumeration where a complete local representation is needed; `delta` returns pages and an opaque `@odata.deltaLink` for future changes. Persist and replay the complete link as an opaque checkpoint. A 410 can require a fresh enumeration.
- Use `GET /me/drive/items/{item-id}/content` from the backend. Graph returns a 302 to a preauthenticated download URL that expires quickly; follow it immediately, and never persist or log that URL. Existing Contexo extractors need to be checked against the selected MIME types before promising formats.
- Suggested initial searchable content: common documents, PDFs, plain text, and metadata/source links. Other formats can be retained as links/metadata and report partial extraction until a format-specific extractor is available.

### Incremental updates, notifications, and deletion

- Delta works for initial scan and subsequent change tracking. Process every `@odata.nextLink` before accepting `@odata.deltaLink`; handle duplicate entries by applying the last observed state. Deleted entries have a `deleted` facet. Folder-level delta can track that folder and descendants, which is a better fit for selected folder scopes than repeatedly enumerating the whole drive.
- Graph change notifications can wake sync workers. Personal OneDrive supports a subscription on the root or a subfolder; OneDrive for Business subscriptions can target only the root folder, and notifications cover the hierarchy. Renew expiring subscriptions and always fetch delta for authoritative state.
- Deleted/tombstone signals can result from deletion or an item leaving the selected hierarchy. If the source is inaccessible or scope membership is ambiguous, mark it unavailable and retain the Contexo copy until confirmed or user action; never delete based on a transient 403/404.
- Microsoft Graph does not offer one fixed request rate for all OneDrive calls. Throttling varies by tenant, app, request type, and workload. Honor `Retry-After` on 429/503, pause related work, and use bounded exponential backoff if no header is returned.

## Deferred provider research: Notion

### Authorization and selection

- Use a public OAuth integration. During authorization, the user chooses which pages to share with the connection; store the returned access/refresh token pair encrypted, along with the workspace and bot/account identity needed to associate resources. Refreshing returns a new access token and refresh token, so update both atomically.
- The API can only return pages and data sources accessible to that connection. The Search endpoint finds pages/data sources by title, supports cursor pagination, and is not full-text content search. It can search without a query for an accessible-resource listing, but its documented search limitations mean it should not be treated as the sole source of truth for nested scope traversal.
- A selected Notion page can contain child blocks and child pages. Retrieve block children with pagination and recursively traverse blocks marked as having children. The result can include text, tables, child pages, files, media, and unsupported block types; preserve source links and report partial extraction instead of dropping unhandled blocks.

### Updates, quotas, and deletion

- Notion webhooks support page-content update events and are preferable to frequent polling when production setup is available. The endpoint must be publicly reachable over HTTPS, and the webhook subscription is configured and verified in Notion's connection settings. Verify HMAC signatures and enqueue a refresh by page ID; events can be aggregated and delayed by a minute or two.
- Use periodic reconciliation as a safety net for missed/paused webhooks and changes in sharing. A missing page or inaccessible block can reflect revoked sharing as well as deletion; do not infer destructive deletion from a single 404. The current webhook overview reviewed here does not establish a reliable deletion event for every selected-resource case, so validate the event reference and retrieval behavior before implementing source deletion.
- Rate limits are plan-dependent and shared at both connection and workspace levels. The current docs specify 180 requests/minute for non-Business/Enterprise plans and 600/minute for Business/Enterprise, plus endpoint-specific limits. Honor `Retry-After` on 429 and 529 responses, with bounded retries, backoff, jitter, and per-workspace scheduling.
- Suggested initial searchable content: page title, supported rich-text/block content, database title/properties where returned, and source URL. Treat embedded files/media as link-only initially unless the chosen file download and extraction path is separately implemented.

## Decisions proposed for approval

These are recommendations, not yet locked product decisions:

1. Allow users to edit sync selection after setup. Deselecting a resource stops future sync but retains its imported Contexo copy and search content.
2. Treat provider folders/pages as sync scopes; do not create mirrored Contexo folders in v1.
3. Let users remove a synced item from Contexo independently of the provider. Keep provider deletion distinct: retain content with a “source unavailable/deleted” state until the user chooses to remove it.
4. If access is revoked outside Contexo, stop sync and retain previously imported content, matching the disconnect rule.
5. Support one account per provider in v1; defer multiple-account UX until requested.
6. Google Drive v1 is file-only with `drive.file` + Picker. Google folder selection is deferred; do not request restricted `drive.readonly` without a separate product and verification decision.
7. Confirm that v1 will use delegated OneDrive `Files.Read`, with strict backend enforcement of selected scopes, and decide whether both personal and work/school accounts are included.

## Official references

- [Google Drive scopes](https://developers.google.com/workspace/drive/api/guides/api-specific-auth)
- [Google Drive search and folders](https://developers.google.com/workspace/drive/api/guides/search-files)
- [Google Drive change tracking](https://developers.google.com/workspace/drive/api/guides/manage-changes)
- [Google Drive download and export](https://developers.google.com/workspace/drive/api/guides/manage-downloads)
- [OneDrive delegated permissions](https://learn.microsoft.com/en-us/onedrive/developer/rest-api/concepts/permissions_reference)
- [OneDrive delta query](https://learn.microsoft.com/en-us/graph/api/driveitem-delta?view=graph-rest-1.0)
- [OneDrive change notifications](https://learn.microsoft.com/en-us/graph/api/subscription-post-subscriptions?view=graph-rest-1.0)
- [OneDrive file downloads](https://learn.microsoft.com/en-us/graph/api/driveitem-get-content?view=graph-rest-1.0)
- [OneDrive item identity](https://learn.microsoft.com/en-us/onedrive/developer/rest-api/concepts/addressing-driveitems?view=odsp-graph-online)
- [Microsoft Graph throttling](https://learn.microsoft.com/en-us/graph/throttling)
- [OneDrive scanning guidance](https://learn.microsoft.com/en-us/onedrive/developer/rest-api/concepts/scan-guidance)
- [Notion authorization and OAuth](https://developers.notion.com/guides/authorization/overview)
- [Notion Search](https://developers.notion.com/reference/post-search)
- [Notion retrieve block children](https://developers.notion.com/reference/get-block-children)
- [Notion webhooks](https://developers.notion.com/reference/webhooks)
- [Notion request limits](https://developers.notion.com/reference/request-limits)
