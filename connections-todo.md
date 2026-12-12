# connections-todo.md

Migration: remove Nango, replace with direct integrations for **Google Drive, Notion, OneDrive**, with folder sync.

How to use: paste the **Agent Prompt** into your coding agent (Claude Code, Cursor, etc.) from the repo root. It points the agent at the Brief and Todo below, so keep this whole file in the repo.

---

## Agent Prompt

```
You are migrating this codebase off Nango and onto direct, per-provider
integrations for Google Drive, Notion, and OneDrive, including automatic
folder sync. Read the Brief in connections-todo.md, then work through the
Todo in order. Do not skip Part 0 (audit). Before changing anything, report
what you found in the audit. Check items off as you complete them.
Match the existing stack, code style, and test setup.
```

---

## Brief

**Product:** a content organization platform. Users connect their own accounts, import their own folders and files, and can mark folders as "synced" so our copy updates when the source changes. There are no agents; nothing is retrieved on a user's behalf except what they chose to import or sync.

**Goal:** remove Nango completely (SDK, config, env vars, webhooks, proxy calls, connection IDs, docs) and replace it with three independent integration modules that share only a small common interface.

### Principles

1. **Least privilege.** Users choose what to share; never request broader scopes than needed.
   - Google: `drive.file` + Google Picker avoids restricted-scope review, **but may not support true folder sync** (see Sync). Scope is an explicit decision in Part 1.
   - OneDrive: Microsoft Graph delegated permissions + OneDrive file picker; request the minimum (`Files.Read` / `Files.Read.All` only if truly needed) plus `offline_access`.
   - Notion: public OAuth integration; the user selects pages/databases at consent.
2. **We own the tokens now.** Store access + refresh tokens encrypted at rest, handle refresh and revocation ourselves, never log tokens.
3. **One module per provider, one shared interface:**
   ```
   connect(user)                -> authUrl
   handleCallback(code, state)  -> stores tokens
   listItems(user, parentId?)   -> normalized items
   importItem(user, itemId)     -> content + metadata
   disconnect(user)
   startSync(user, rootId)      -> registers watch/subscription, runs initial full sync
   syncChanges(connectionId)    -> applies delta from stored cursor
   renewSubscriptions()         -> scheduled job
   stopSync(user, rootId)       -> removes watch/subscription; keep or purge data per user choice
   ```
4. **Normalized item shape:**
   `{ provider, externalId, name, type: file|folder|page, mimeType, parentExternalId, size, modifiedAt, url }`
5. **Notion has no real folders.** Map page/database trees onto our folder model and convert blocks to our internal content format.
6. **No dual-running forever.** Migrate, verify, delete Nango. No dead code, no leftover feature flags.

### Sync requirements

- Users mark folders/pages as "synced". When the source changes (add, edit, rename, move, delete), our copy updates automatically.
- **One-way sync: provider → us.** The provider is the source of truth. We never write back.
- Use push notifications (webhooks) as a **trigger** and cursor-based change APIs as the **source of truth**. Webhooks can be missed, duplicated, or delayed, so always keep a polling fallback.
- Webhook handlers must be fast: verify, enqueue a sync job, return 2xx. All real work happens in a background queue.
- Sync must be idempotent and resumable. Store a per-connection, per-folder cursor and last-synced timestamp.
- Handle: create, update, rename, move (in/out of synced scope), delete, permission loss, and cursor invalidation (full resync).
- Per-provider rate limits and renewal of expiring webhook subscriptions are our responsibility.

### Legacy context

This codebase previously had a **working direct Google Drive integration** before the move to Nango. Look for it before writing new code. Check, in order:

1. **Current files:** leftover Google OAuth code, `googleapis` / google-auth dependencies, Drive routes, picker code, env vars (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, redirect URIs).
2. **Git history:** `git log --all -S "googleapis" --oneline`; look for deleted files and the commits where Nango replaced it. Restore the old implementation as a starting point rather than rewriting from scratch.
3. **Database:** any tables/columns still holding Google access/refresh tokens from the old integration.

Do not assume the legacy code is correct or secure. Review it against the principles above (scopes, token encryption, state/CSRF, refresh handling) and update it.

### Constraints

- Existing users have Nango-held connections; plan for them (Part 0).
- Never commit secrets. Use env vars; update `.env.example`.
- Deliverables: working code, tests, updated docs, and a short `MIGRATION.md` noting what changed and what ops must do (new OAuth apps, env vars, redirect URIs).

---

## Todo

### Part 0: Audit and shared foundation (do first)

**Audit**
- [x] Find Nango references across code, config, env examples, docs, and manifests; inventory in `docs/connections-migration-audit.md`
- [x] List Nango usages: Connect and proxy calls, connection IDs, frontend UI, and imported-item metadata
- [ ] Document the current data model for connections and which users have live ones
- [x] Decide the migration path for existing users: require reconnect by default and preserve imported content; investigate token reuse only after verifying ownership and validity

**Recover legacy Google Drive integration**
- [x] Search current code AND git history for the old direct Google Drive integration; record recoverable and outdated pieces in the audit
- [ ] Find the Google credentials; identify which Google Cloud project and OAuth client they belong to (env files, config, CI secrets)
- [ ] Check whether any secrets are committed to the repo or its history; if so, rotate them in Google Cloud Console and move to env vars
- [ ] Check whether Nango was using YOUR Google OAuth client or Nango's own (decides whether existing users must reconnect)
- [ ] Check the DB for old Google tokens; decide whether they're still usable (see Part 1)

**Shared foundation**
- [ ] Add `integrations/` module with the shared interface + normalized item type
- [ ] Add token storage: encrypted columns/table (provider, userId, access, refresh, expiresAt, scopes) plus a refresh helper with locking to avoid concurrent refresh races
  - [x] Reuse encrypted credential storage and add locked refresh helpers for the retained direct Google/OneDrive path and staged Notion OAuth.
  - [ ] Verify concurrent refresh against PostgreSQL and integrate token lifecycle handling into all active provider flows.
- [ ] Add OAuth `state` generation/verification (CSRF protection) and a shared callback route pattern
  - [x] Add one-time, user-bound Notion OAuth state and callback endpoint; Google/OneDrive direct OAuth state already exists.
  - [ ] Complete a shared callback pattern and verify the active flows end to end.
- [ ] Add env vars to `.env.example`; document redirect URIs
  - [x] Add Notion OAuth client settings and callback URI to `apps/api/.env.example`.
  - [ ] Complete provider setup and cutover documentation.
- [ ] Add shared error types: `TokenExpired`, `RevokedAccess`, `RateLimited`, `NotFound`
- [ ] Add job queue + worker (retries with backoff, dead-letter handling, per-connection concurrency limit of 1)
  - [x] Add persistent queue operations with leases, retries, dead-letter state and per-connection concurrency constraints; run rollback-only PostgreSQL tests.
  - [x] Add a lease-fenced worker execution boundary and polling enqueue helper.
  - [ ] Implement provider sync adapters, run and deploy the worker/scheduler, and add monitoring.
- [x] Add `sync_state` table: connectionId, rootExternalId, cursor, subscriptionId, subscriptionExpiresAt, lastSyncedAt, status, lastError (migration 013, applied to development as `provider_sync_roots`)
- [ ] Add `synced_items` mapping: externalId ↔ internal content id, plus etag/version/modifiedAt to skip unchanged items
  - [x] Add mapping and version fields in `provider_synced_items` (migration 013, applied to development).
  - [ ] Use the mapping and versions in provider sync to skip unchanged items.
- [ ] Add a public webhook route per provider with signature/validation handling and immediate enqueue
  - [x] Add Google channel-token/resource validation and Microsoft validation-token/clientState handlers that enqueue jobs; apply migration 015 to development.
  - [x] Add Notion bootstrap verification and raw-body HMAC validation; apply migration 016 to development.
  - [ ] Register and renew subscriptions and verify provider delivery end to end.
- [ ] Add scheduled jobs: polling fallback (e.g. every 15-60 min), subscription renewal, stale-sync detector
- [ ] Define change handling rules: add, update, rename, move-in, move-out (treat as delete from synced scope), delete (soft-delete first, with retention window), permission revoked (mark connection "needs reconnect", don't delete data)
- [ ] Add UI: "keep in sync" toggle per folder, sync status, last synced time, error state with reconnect prompt

---

### Part 1: Google Drive

**Setup and reuse**
- [ ] Reuse the existing Google Cloud project and OAuth client if it's yours, rather than creating a new one
- [ ] Review the OAuth consent screen: declared scopes, verification status (testing vs. production), authorized redirect URIs. Update redirect URIs to the new callback route
- [ ] Compare the old integration's scopes against the plan. If the old one used a broad scope and was already verified, note it; changing scopes may trigger re-verification. If it only ran in "testing" mode, it is limited to 100 test users and needs verification before launch
- [ ] **DECISION: scope for sync.** `drive.file` (no restricted-scope review, but newly added files in a picked folder may be invisible) vs. `drive.readonly` (full folder sync; requires Google verification + security assessment). Test what `drive.file` actually exposes for new files in a picked folder before deciding; document the result
- [ ] Test any old stored refresh tokens; if valid and the scope covers what sync needs, existing users may not need to reconnect. If invalid, revoked, or plaintext, require reconnect and purge the old ones
- [ ] Re-encrypt any reused tokens at rest before keeping them

**Connect and import**
- [ ] Implement connect + callback + token refresh + revoke
  - [x] Mount the retained direct OAuth routes, serialize refresh, and wire staged native Drive requests into the existing manual import screen.
  - [x] Add direct disconnect in the UI, preserve imported content, pause sync roots, and attempt Google token revocation.
  - [ ] Verify the direct flow, refresh and revocation against a real Google account.
- [ ] Integrate Google Picker on the frontend (multi-select, folders enabled)
- [ ] Verify what folder selection actually grants; if children aren't accessible, implement the workaround (e.g. Picker per folder contents or per-file selection) and document the limitation
- [ ] Implement `listItems` / `importItem`; export Google Docs/Sheets/Slides via export endpoints, download binaries via `alt=media`
- [ ] Normalize to the shared item shape; handle pagination and shortcuts

**Sync**
- [ ] Initial sync: list the folder tree; store `changes.getStartPageToken` BEFORE listing so no changes are missed during the initial import
- [ ] Incremental sync: `changes.list` from the stored page token; filter to items under synced roots (resolve parents; handle items moved in/out); persist the new token only after applying changes successfully
  - [x] Add start-token and paginated changes readers that return the next cursor without committing it.
  - [ ] Integrate initial traversal, selected-root filtering, change application and atomic cursor updates.
- [ ] Push notifications: `changes.watch` to an HTTPS endpoint, verify channel id/token headers; notifications carry no payload, so just enqueue a sync
- [ ] Renew watch channels before expiry (they expire; schedule renewal and recreate on failure)
- [ ] Handle 410/invalid token → full resync of that root

**Tests**
- [ ] Token refresh, revoked access, large files, Google-native formats
- [ ] Rename, move in/out, trash vs. permanent delete, shared-drive items, duplicate/missed notifications

---

### Part 2: Notion

**Setup and connect**
- [ ] Create a public Notion integration, set the redirect URI and capabilities (read content only unless writing is needed)
- [ ] Implement connect + callback and integrate them into the active Notion flow
  - [x] Add staged direct Notion OAuth endpoints, one-time state, encrypted token storage, workspace/bot metadata and a locked token refresh helper; apply migration 014 to development.
  - [x] Wire direct credentials and refresh into Notion import and UI while preserving the existing flow during migration.
  - [x] Add direct disconnect in the UI, preserve imported content, pause sync roots, and attempt Notion token revocation.
  - [ ] Verify with a real OAuth app and complete the provider cutover.

**Import**
- [ ] Implement search/list for pages and databases the user shared
- [ ] Map page/database tree → our folder model (decide: database = folder, child pages = items)
- [ ] Fetch block children recursively with pagination; convert blocks to our internal content format; define a fallback for unsupported blocks
- [ ] Handle rate limits (~3 req/s) with queue/backoff

**Sync**
- [ ] Prefer integration webhooks (page/database content and property events); verify the signature header and the one-time verification token on setup. Confirm current event types in Notion's docs before coding
  - [x] Add a bootstrap-protected verification-token receiver and HMAC validation of raw event bytes.
  - [ ] Configure the subscription and verify the selected event types and live delivery.
- [ ] Events can be batched and are not guaranteed: on each event, refetch the affected page/subtree rather than trusting the payload
- [ ] Polling fallback: search/query by `last_edited_time` since last sync. Note a parent's `last_edited_time` may not change when nested block content changes, so compare per page
- [ ] Detect deletions/archival and pages that lose access (integration access removed by user); mark and keep data
- [ ] Coalesce rapid events with a debounce (e.g. 30-60 s)

**Tests**
- [ ] Nested pages, databases, unsupported blocks, access removed by user
- [ ] Edit nested block, move page, archive page, database row added

---

### Part 3: OneDrive

**Setup and connect**
- [ ] Register an app in Microsoft Entra; choose account types (personal only vs. work/school vs. both) and document the choice
- [ ] Set the redirect URI; request minimal Graph delegated scopes + `offline_access` for refresh tokens
- [ ] Implement connect + callback + refresh + revoke
  - [x] Mount direct OAuth routes and wire staged native Graph requests into the existing manual import screen; limit direct sign-in to personal accounts.
  - [x] Add direct disconnect in the UI, preserve imported content, pause sync roots, and remove locally stored credentials.
  - [ ] Verify the flow and Microsoft disconnect behavior with a real personal account.

**Import**
- [ ] Integrate the OneDrive file picker on the frontend
- [ ] Implement `listItems` (drive items/children, pagination via `nextLink`) and `importItem` (download via content endpoint)
- [ ] Handle personal vs. work/school differences (drive IDs, SharePoint-backed items) if both are supported

**Sync**
- [ ] Initial sync via `/delta` on the synced root; store the returned `deltaLink` as the cursor
- [ ] Incremental sync: call the stored `deltaLink`, follow `nextLink` pages, persist the new `deltaLink` only after success
  - [x] Add a paginated OneDrive delta reader with duplicate handling, continuation URL validation, 410 detection and 429 retry information.
  - [ ] Verify selected-folder delta behavior with a personal account and integrate change application and atomic cursor storage.
- [ ] Change notifications: create a Graph subscription on the drive root, handle the validation-token handshake, verify `clientState`
- [ ] Subscriptions expire (limited lifetime) and must be renewed; schedule renewal and recreate on failure
- [ ] Handle 410 `resyncRequired` → full resync
- [ ] Personal and work/school accounts differ in delta and subscription limits (e.g. subscriptions on root only); test both if both are supported

**Tests**
- [ ] Refresh, throttling (429 `Retry-After`), large files, deleted items
- [ ] Delete, move, rename, expired subscription

---

### Part 4: Remove Nango

Runtime removal was requested before provider verification. Historical mentions remain in this checklist, the audit, and migration 017; production deployment and live tests remain outstanding.

- [x] Switch the frontend Connect UI to the three new flows
- [x] Remove Nango SDK/packages, runtime config, env vars, webhooks, and routes
- [x] Remove any Nango sync scripts and webhook receivers from the application
- [x] Migrate stored legacy imported-item identifiers on development without deleting saved items (migration 017; apply to production before deployment)
- [ ] Remove Nango from CI, docker, infra, and docs
- [ ] `grep -ri nango` returns nothing
- [x] Write `MIGRATION.md` (new OAuth apps, env vars, redirect URIs, user reconnect messaging)
- [ ] End-to-end test per provider: connect → pick → import → sync a change → disconnect
- [ ] Verify sync works via webhook AND via polling fallback (with webhooks disabled)
- [ ] Add monitoring/alerts: sync lag, failed jobs, subscriptions nearing expiry

---

## Notes and risks

- **Google scope vs. sync:** `drive.file` only covers files the user picked or the app created, so true folder sync on Drive likely needs `drive.readonly`, a restricted scope requiring Google verification and a paid security assessment. Start verification early; it can take days or weeks.
- **Committed secrets:** if the old Google client secret appears anywhere in git history, rotate it. Deleting it from current files doesn't remove it from history.
- **Redirect URIs:** the callback URL will likely change, and Google/Microsoft reject any URI not registered on the client.
- **Old tokens:** only work if issued to the same OAuth client and not revoked by the user. Tokens issued through Nango's own Google app won't work with yours.
- **Webhooks are hints, not truth:** always keep cursors and a polling fallback.
