# Contexo Neon Network Transfer Audit

**Audit date:** 2026-12-15  
**Scope:** Read-only review of the current FastAPI, Next.js, and Neon-backed database behavior. No code, database, schema, index, migration, configuration, or infrastructure was changed.

## A. Executive summary

The strongest confirmed application-level transfer candidate is the Space extraction status polling flow. `SpaceWorkspace` requests `/spaces/{space_id}/extractions` immediately and every 2.5 seconds, including while the Extraction tab is hidden. The route returns the full JSON extraction result for every item in that Space, plus progress metadata. The UI card uses progress, stage, status, counts, and error fields. It also reads a message from `data.extraction.message` for images. Most of the returned extraction document is not needed to render progress.

In the current Neon snapshot, the extraction endpoint's selected JSON values total about **222 KB in PostgreSQL's internal JSONB-size measure across all 26 Space-extraction rows**. The largest Space's selected values total about **125 KB**, before PostgreSQL protocol framing and API JSON serialization. This is a response-content size estimate, not measured wire traffic. At a 2.5-second interval, that largest current Space could cause roughly 1,440 full responses per hour while open. Actual traffic depends on time spent in a Space, concurrency, response serialization, and caching, none of which were measured. This polling flow is a plausible material contributor to the reported 4.2 GB.

Other likely contributors are item-list APIs returning full extracted text for cards, unbounded folder-item results, and frontend category loading that walks every 200-row page and retains every full response. These are confirmed payload patterns; their actual contribution to the reported transfer cannot be assigned without request counts and byte telemetry.

The reported transfer metric is consistent with Neon branch telemetry: **4,201,212,259 bytes** of branch data transfer, approximately 4.20 decimal GB, observed at **2026-12-15 17:38:06 UTC**. This is a branch-level cumulative metric in the available result, with no reset timestamp. It does not identify which query or service used those bytes. The branch's reported logical size at that observation was 37,855,232 bytes. That differs from the approximate 0.1 GB storage figure supplied in the request, likely because the figures represent different moments or storage metrics. They should not be treated as directly comparable without checking the exact Neon dashboard metric and period.

**Most likely subsystem:** Frontend-triggered API reads of oversized result sets, especially Space extraction polling. The database queries and response projections make those requests large. Background workers are a weaker candidate for read transfer based on the inspected query bounds. No available evidence establishes the precise share attributable to frontend, backend, queries, or workers.

## B. High-risk queries and response payloads

### 1. Space extraction status polling — HIGH

- **Frontend:** `apps/web/src/components/spaces/SpaceWorkspace.tsx`, `pollExtractions` and its `useEffect` around lines 39–40.
- **API:** `apps/api/app/api/routes/spaces.py`, `list_extractions` around lines 73–88.
- **Tables:** `space_item_extractions`, `space_items`, `item_extractions`, `document_extraction_results`.
- **Query behavior:** Selects all extraction rows in the Space, including `coalesce(sx.data,d.data) AS data` and `coalesce(sx.extracted_text,e.extracted_text) AS extracted_text`. There is no pagination or projection that limits the response to progress fields.
- **Frequency:** Confirmed 2.5-second interval while a `SpaceWorkspace` is mounted. The effect does not check `activeTab` or `document.hidden`. It is started when the Space component mounts, including with Items active.
- **Current data-size evidence:** Read-only aggregate on the audited branch found 26 Space-extraction rows. The selected JSONB values total 222,299 bytes by `pg_column_size`, and the largest per-Space sum is 124,972 bytes. `pg_column_size` is an estimate of stored JSONB value size, not serialized response bytes. Exact response bytes and call count are unavailable.
- **Why it matters:** Repeatedly transmits extraction documents through Neon-to-API for a view that primarily displays status and counters. Every active browser session can repeat that transfer. The current response is small in absolute terms, but repetition can multiply it considerably.
- **Recommendation:** Split the compact progress/status response from the full extraction result endpoint. Return only item identity/title, status, stage, counts, updated time, and error/message summary. Fetch full extraction JSON only when a user opens the relevant content. Poll only while the Extraction view is active and a row is pending/running, use a longer interval with backoff, stop when the tab is hidden, and stop after terminal status. Consider conditional requests or server-sent updates after measuring whether polling remains material.

### 2. Item list responses include extracted text — HIGH potential, unquantified

- **Space list:** `apps/api/app/services/spaces.py`, `list_items` around lines 65–85, returned by `apps/api/app/api/routes/spaces.py:list_items`.
- **Collection list:** `apps/api/app/services/items.py:list_items_for_user` around lines 38–68 and `apps/api/app/api/routes/items.py:list_items`.
- **Recents:** `apps/api/app/services/items.py:list_recent_items_for_user` around lines 72–102 and `/recents`.
- **Folders:** `apps/api/app/services/folders.py:list_folder_items_for_user` around lines 377–395; query has no `LIMIT` or cursor.
- **Schema:** `apps/api/app/schemas/items.py:ItemResponse` includes unbounded `extracted_text`.
- **Tables:** `saved_items`, `space_items`, `space_item_extractions`, `item_extractions`, `document_extraction_results`, `folder_items`.
- **Frequency and size:** The Collection and Space endpoints are paginated up to 200 items per call, and recents are paginated. The folder endpoint is unbounded. Per-row text lengths, request frequencies, and actual response bytes were not measured.
- **Why it matters:** Cards and list rows commonly need title, URL, type, and a short preview, while full article, OCR, or transcript text can be substantially larger. Repeated views reload it. `ItemResponse` makes this full field part of normal list responses.
- **Recommendation:** Create a list-card projection with a bounded excerpt and omit full extracted text. Retrieve full text from a detail/content endpoint. Add pagination to folder results and progressively load rows. Preserve full-text search server-side so this change does not impair search.

### 3. Category frontend loads every page into one result — MEDIUM/HIGH potential, unquantified

- **Frontend:** `apps/web/src/lib/api.ts:fetchCategoryItems` around lines 297–311.
- **Backend:** `/items` endpoint and `items_service.list_items_for_user`.
- **Behavior:** Requests 200 items repeatedly until a short page is returned, then returns the complete collection to the caller. Each item response includes `extracted_text`.
- **Frequency and size:** Confirmed pagination loop, but invocation frequency, collection sizes at runtime, and response bytes were not measured.
- **Why it matters:** Opening a large category can transfer every item and all extracted text even if only the first viewport is visible. It overlaps with finding 2 and can amplify it.
- **Recommendation:** Keep pagination in the UI and fetch the next page on scroll or explicit navigation. Use a lightweight card response without complete extracted text.

### 4. Space view reload refetches Space and folders on filter changes — MEDIUM

- **Frontend:** `apps/web/src/components/spaces/SpaceWorkspace.tsx`, `reload` around line 37.
- **Behavior:** One `Promise.all` requests the Space, folders, and items whenever search, sort, type, source, or page changes. The Space and folder lists do not depend on most of those parameters, so they are refetched unnecessarily.
- **Size and frequency:** The duplicate calls are confirmed by code; bytes and number of user interactions were not measured. These payloads are likely smaller than extraction documents and extracted text.
- **Recommendation:** Load Space metadata and folders on mount or when the Space ID changes. Reload only items when item filters change. Debounce search input and avoid overlapping stale requests.

### 5. Import jobs status polling — MEDIUM/LOW

- **Frontend:** `apps/web/src/components/connections/ImportJobs.tsx` polls every 4 seconds while the page is visible. It is mounted by `apps/web/src/components/dashboard-shell.tsx`.
- **API:** `apps/api/app/api/routes/import_jobs.py:list_jobs` returns at most 30 rows, selecting progress JSON but excluding the import `payload`.
- **Worker scanner:** `apps/api/app/api/routes/import_jobs.py:_scan` checks for up to 100 queued/stale job IDs every 2 seconds.
- **Why it matters:** Frequent polling adds query volume, but the API response is bounded to 30 rows and does not include source import payloads. The scanner's returned data is only IDs. Compared with repeated extraction JSON and full text, this is a lower transfer candidate.
- **Recommendation:** Poll only while there are queued/running jobs, pause in hidden tabs, and back off when jobs are idle. Do not prioritize this ahead of reducing extraction and item-list payloads.

## C. Frontend request analysis

| Finding | Evidence | Assessment |
|---|---|---|
| Extraction status is polled every 2.5 seconds regardless of selected Space tab | `SpaceWorkspace.tsx:39–40`; polling effect has no active-tab or visibility guard | Confirmed frequent requests and full-result query; likely highest-impact frontend trigger |
| A Space filter change refetches Space metadata, folders, and items together | `SpaceWorkspace.tsx:37` | Confirmed redundant API calls for metadata and folders |
| Category loading walks the complete category in 200-item pages | `api.ts:297–311` | Confirmed all-pages loading behavior |
| Card/list API schema carries complete extracted text | API list functions and `ItemResponse` | Confirmed response projection; actual use/size varies |
| Import job polling continues every 4s on visible dashboard shell | `ImportJobs.tsx:23`, mounted in dashboard shell | Confirmed; smaller bounded response, lower priority |

No browser network capture, request counter, or response-size telemetry was available. Therefore request volumes and browser-side payload bytes are not measured.

## D. Extraction and background worker analysis

- `apps/api/app/services/extraction_worker.py:run_once` claims at most one extraction job per iteration (`LIMIT 1`) and reads only job/extraction metadata before performing provider or file work. The worker loop in `apps/api/app/main.py` sleeps 3 seconds when no job is available and 0.25 seconds after processing a job. This is not an unbounded bulk-read pattern.
- Image/document extraction reads file bytes from object storage or a provider and processes them in the worker. Those object-storage/provider bytes do not count as Neon database transfer unless content is read from or written to Neon. The database reads shown for locating storage keys and item metadata are narrow projections.
- The extraction worker writes the extraction JSON to global extraction storage and mirrors it into Space-level extraction rows. Read-only comparison found 17 populated Space JSON values linked to global extraction rows, and **all 17 JSON values were equal** to the corresponding global `item_extractions.data`. The same check found 7 non-null Space extracted-text values, all equal to the linked global text. This confirms redundant persisted values in the current snapshot. However, the progress endpoint uses `coalesce` and returns one chosen value per row, so this duplication does not mean that endpoint sends both copies at once. The main transfer concern is that it sends the full value repeatedly. Removing the mirror is a storage/write and future-read optimization whose exact transfer savings depend on remaining query projections.
- The import scanner queries IDs only, at most 100 per 2-second scan. The API status endpoint returns at most 30 progress rows and excludes the job payload. No evidence indicates large import-worker result sets.
- Provider API traffic (AnyAPI/Apify), object storage downloads, and browser-to-API traffic are separate from Neon database network transfer. They may affect other bills and latency, but cannot be attributed to Neon transfer from the code reviewed here.
- No evidence was found that the extraction worker repeatedly downloads the same input due to its queue query itself. Provider retry behavior can repeat external fetches, but available request-level provider logs and transfer counters were not provided for a quantitative assessment.

## E. Database and Neon findings

### Confirmed telemetry

- Neon branch-level `data_transfer_bytes`: **4,201,212,259 bytes** at `2026-12-15T17:38:06Z` (2026-12-15 23:08:06 India time). This is consistent with the 4.2 GB reported. The tool result had no `last_reset_at`, so the precise accumulation period is unknown.
- Branch-level `logical_size`: **37,855,232 bytes** at the same observation. This is not necessarily the same storage metric or sampling window as the approximately 0.1 GB figure supplied by the user.
- Current extraction data snapshot, via read-only SQL on the audited branch:
  - `item_extractions`: 36 rows; 27 rows with data; JSONB values total 481,348 bytes by `pg_column_size`.
  - `space_item_extractions`: 26 rows; 17 with data; JSONB values total 196,579 bytes.
  - All 17 populated Space JSON values linked to global extraction rows matched exactly.
  - Seven non-null Space text values linked to global rows matched exactly. Their aggregate byte length in the query was zero, which suggests these are empty strings rather than large text payloads in this snapshot.
  - The extraction status query's `coalesce(sx.data,d.data)` values totaled 222,299 bytes by PostgreSQL JSONB size across the 26 rows. Largest per-Space total was 124,972 bytes. These are stored-value estimates, not network measurements.
- `pg_stat_statements` was unavailable. Neon inspect `outliers` and `calls` require that extension. Installing the extension would modify the database and was not authorized, so it was not installed.
- Neon `pg_endpoint` query logs for the requested recent 24-hour window returned no rows. There are consequently no log-derived per-query byte counts or request counts.

### What statistics cannot establish

The available query statistics do not expose exact bytes transferred per query. Even where `pg_stat_statements` is available, calls, rows, elapsed time, and block counters are not network-byte counters. The branch-level transfer metric confirms cumulative transfer but cannot apportion it between a query, API endpoint, worker, or service. API response byte instrumentation and a time-aligned Neon transfer series are needed to attribute exact shares.

## F. Prioritized recommendations

| Priority | Recommendation | Evidence / savings estimate |
|---|---|---|
| HIGH | Make the extraction status response a compact progress projection. Fetch full JSON/text only on demand. Poll only while visible and actively processing, at a backed-off interval. | Full extraction JSON on a 2.5s poll is confirmed. Largest current Space selected JSON is ~125 KB by stored-value measure. Savings are unquantified because actual requests, wire bytes, and open durations are unknown. |
| HIGH | Remove complete `extracted_text` from list-card responses. Return a bounded excerpt and add a separate content endpoint. | Confirmed in Collection, Recents, Space, and folder query paths. Potential impact rises with document size and page count; savings are unquantified. |
| HIGH | Replace category all-pages loading with viewport-driven pagination. | Confirmed all-pages loop in `fetchCategoryItems`; overlaps with full-text list payload. Savings unquantified. |
| MEDIUM | Split Space metadata/folder loading from item-filter reloads and debounce search. | Confirmed redundant calls on filter changes; payload likely modest. Savings unquantified. |
| LOW/MEDIUM | Pause/back off import-job status polling when no jobs are active. | Confirmed 4-second polling, but response is capped at 30 rows and omits job payload. Lower likely impact. |
| MEDIUM | Avoid persisting identical Space-level extraction JSON when a global result can be referenced. Keep Space-specific status/enrichment where required. | Data equality confirmed for current linked rows. Transfer savings are unquantified because the primary Space status query selects only one coalesced copy, and any redesign must preserve the Space UI semantics. |

No numeric savings claim is made. The 4.2 GB metric is branch-wide cumulative data transfer and cannot be apportioned using the telemetry available in this audit.

## G. Recommended implementation order

1. Instrument API response bytes and request counts by route, without logging content. Add client request timing or server request metrics for `/spaces/{id}/extractions`, `/items`, `/recents`, and `/folders/{id}/items`. Record route, response size, status, duration, and request ID. Keep user and content identifiers out of metric labels.
2. Introduce a compact Space extraction progress projection and make polling visibility-, tab-, and state-aware. Compare route response bytes and calls before and after.
3. Introduce lightweight item-card responses without full extracted text and a separate endpoint for full extraction content.
4. Change category loading and folder views to request only the visible page. Add server-side folder pagination before switching the frontend.
5. Remove redundant Space/global extraction payload mirroring only after validating current consumers and Space-specific status/enrichment requirements.
6. Re-evaluate Neon transfer over the same interval as API metrics. If query-level attribution is needed, enable supported query telemetry only after separately approving any database extension or instrumentation changes.

## Top five likely sources

1. Repeated full extraction JSON from `/spaces/{space_id}/extractions`, polled every 2.5 seconds.
2. Full `extracted_text` fields in Collection/Space/Recents list responses.
3. Category pages loaded completely by `fetchCategoryItems` instead of by viewport.
4. Unbounded folder item list responses containing full extracted text.
5. Repeated refetches of Space metadata and folder lists on item filter changes, plus the 4-second import status polling as a lower-volume source.

## Root-cause classification

The evidence points most strongly to **frontend request patterns combined with backend query projections**. The frontend causes repeated and broad reads; the backend sends full extraction/text payloads for views that need only summary data. The database is the source of those payloads, but there is no query-level network metric proving a specific SQL statement's share. Background workers are not the primary suspect based on their bounded database reads; provider and object-storage transfer is outside Neon transfer unless it passes through the database.

**Confirmed:** The route and polling behavior; the full payload projection; current stored result sizes; branch transfer total; duplicated extraction equality.  
**Suspected/unquantified:** The share of 4.2 GB caused by each route, actual call count over the accumulation period, serialized/wire response sizes, actual text payload sizes over time, and any impact from deployment or multiple concurrent users.

## H. Optimization implementation status

The application changes below address the highest-confidence transfer paths from this audit. No schema changes or migrations were added, and no production database was modified.

### Space extraction updates

- `GET /spaces/{space_id}/extractions` now returns progress fields and a short message summary without extraction JSON or extracted text.
- `GET /spaces/{space_id}/extractions/events` sends an initial persisted status snapshot, then reads the latest persisted status only after a relevant in-process notification. Idle keep-alives do not query Neon.
- Notifications are published after Space membership changes, retry requests, and committed worker progress or completion updates. The queue coalesces repeated updates, while Neon remains the source of truth.
- `SpaceWorkspace` opens the update stream only on the Extraction tab, aborts it while the browser tab is hidden, and retries a broken stream with backoff. It does not run the former 2.5-second database polling loop.

The notification registry is process-local. It fits the current API-hosted worker arrangement. If API and extraction workers are later split across processes or replicas, use a cross-process notification mechanism so an SSE connection can receive worker updates from elsewhere. Reconnecting always loads the latest persisted state.

### List responses and frontend loading

- Collection, Recents, Search, Space, and folder-item list queries select explicit columns and cap extracted-text previews at 500 characters. The single-item detail route can still return full extracted text when explicitly requested.
- Folder and upload-format item endpoints are bounded with a default page size of 50 and a maximum of 200. Their views load further pages on request.
- Category loading now requests one page instead of walking through every page at mount.
- Imported-folder items are paginated and omit extracted text from list results.
- Import-job refreshes run only while jobs are queued or running and the browser tab is visible. The 4-second interval is retained for this separate job surface because it has no event stream.

### Instrumentation and validation

The API response middleware records route, method, status, serialized response byte count, duration, and optional row-count, large-field, and database-work headers. It does not inspect or log response content. These measurements are available after deployment for route-level comparisons.

Validation after implementation completed on 2026-12-16. The API suite passed with 125 tests and 2 skipped. Frontend TypeScript checking passed. ESLint on the changed frontend files reported zero errors and one existing `window.location.assign()` warning in `folder-contents.tsx`.

Exact before-and-after wire bytes, request frequencies under normal use, and Neon branch transfer deltas were not measured locally. The changes therefore do not establish that Neon transfer usage has decreased. After deployment, compare per-route response-byte totals and request counts over equivalent traffic windows, then compare Neon transfer deltas over the same windows. Exercise a Space with active and completed jobs, confirm SSE updates appear without repeated extraction-status requests, and verify list pages request only the selected 50-row pages.

Neon-backed integration checks could not be completed locally because the configured development database hostname failed DNS resolution during API worker startup. The status and event paths were therefore validated by code review and automated tests, not by a live database exercise. Resolve that connectivity issue before claiming the end-to-end Space workflow is verified.
