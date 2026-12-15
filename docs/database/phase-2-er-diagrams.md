# Phase 2 — before and after entity relationships

These diagrams express logical relationships. Composite owner keys and detailed cardinality/optionality are specified in the [target architecture](phase-2-target-architecture.md); diagrams do not imply a live foreign key where labeled logical. The existing catalog is authoritative for the December 14 development snapshot.

## Before: Collection and extraction

```mermaid
erDiagram
    NEON_AUTH_USER ||--o| PROFILES : "logical subject; no FK"
    CATEGORIES ||--o{ SAVED_ITEMS : classifies
    CATEGORIES ||--o{ FOLDERS : groups
    FOLDERS o|--o{ FOLDERS : parent
    FOLDERS ||--o{ FOLDER_ITEMS : contains
    SAVED_ITEMS ||--o{ FOLDER_ITEMS : member
    SAVED_ITEMS o|--o{ UPLOADED_ASSETS : file
    SPACES ||--o{ SPACE_ITEMS : includes
    SAVED_ITEMS ||--o{ SPACE_ITEMS : appears_in
    SPACE_ITEMS ||--o| SPACE_ITEM_EXTRACTIONS : progress_and_payload
    ITEM_EXTRACTIONS o|--o{ SPACE_ITEM_EXTRACTIONS : repeated_result
    SAVED_ITEMS ||--o{ ITEM_EXTRACTION_ITEMS : link
    ITEM_EXTRACTIONS ||--o{ ITEM_EXTRACTION_ITEMS : link
    ITEM_EXTRACTIONS ||--o{ ITEM_EXTRACTION_JOBS : queue
    ITEM_EXTRACTIONS ||--o| DOCUMENT_EXTRACTION_RESULTS : document_payload
    ITEM_EXTRACTIONS o|--o{ ANYAPI_REQUESTS : provider_calls
```

## Before: integrations and sync

```mermaid
erDiagram
    CONNECTED_ACCOUNTS ||--o| CONNECTED_ACCOUNT_SECRETS : credentials
    CONNECTED_ACCOUNTS ||--o{ SYNC_SELECTIONS : selected_resources
    CONNECTED_ACCOUNTS ||--o{ SYNC_STATES : legacy_mappings
    SYNC_SELECTIONS o|--o{ SYNC_STATES : selection
    SAVED_ITEMS o|--o{ SYNC_STATES : mapped_item
    CONNECTED_ACCOUNTS ||--o{ PROVIDER_SYNC_ROOTS : native_roots
    PROVIDER_SYNC_ROOTS ||--o{ PROVIDER_SYNC_JOBS : jobs
    PROVIDER_SYNC_ROOTS ||--o{ PROVIDER_SYNCED_ITEMS : external_objects
    SAVED_ITEMS o|--o{ PROVIDER_SYNCED_ITEMS : mapped_item
    IMPORTED_FOLDERS ||--o{ IMPORTED_FOLDER_ITEMS : contains
    SAVED_ITEMS ||--o{ IMPORTED_FOLDER_ITEMS : included
    SPACES ||--o{ SPACE_FOLDERS : attaches
    IMPORTED_FOLDERS ||--o{ SPACE_FOLDERS : attached
    SAVED_ITEMS ||--o| NOTION_IMPORTED_PAGES : notion_payload
    SAVED_ITEMS o|--o{ NOTION_IMPORTED_PAGES : parent_page
    IMPORTED_FOLDERS o|--o{ IMPORT_SUGGESTIONS : suggestion
    SAVED_ITEMS o|--o{ IMPORT_SUGGESTIONS : suggestion_item_or_parent
```

OAuth states, import jobs, webhook secret and migration ledger are independent supporting records in the before model; the detailed inventory records their keys and ownership.

## After: owned content, shared extraction and Space context

```mermaid
erDiagram
    NEON_AUTH_USER ||--o| APP_USERS : "verified subject mapping"
    APP_USERS ||--o| PROFILES : owns
    APP_USERS ||--o{ SAVED_ITEMS : owns
    APP_USERS ||--o{ SPACES : owns
    APP_USERS ||--o{ FOLDERS : owns
    CATEGORIES ||--o{ SAVED_ITEMS : classifies
    FOLDERS o|--o{ FOLDERS : parent
    FOLDERS ||--o{ FOLDER_ITEMS : contains
    SAVED_ITEMS ||--o{ FOLDER_ITEMS : member
    SPACES ||--o{ SPACE_ITEMS : contains
    SAVED_ITEMS ||--o{ SPACE_ITEMS : member
    SAVED_ITEMS ||--o{ CONTENT_VERSIONS : versions
    INPUT_MANIFESTS o|--o{ CONTENT_VERSIONS : snapshot
    INPUT_MANIFESTS ||--|{ INPUT_OBJECTS : immutable_objects
    CONTENT_VERSIONS o|--o{ UPLOADED_ASSETS : upload_reference
    CONTENT_VERSIONS ||--o{ ITEM_EXTRACTION_ITEMS : bound_input
    ITEM_EXTRACTIONS ||--o{ ITEM_EXTRACTION_ITEMS : reusable_identity
    ITEM_EXTRACTIONS ||--o{ ITEM_EXTRACTION_JOBS : requested_runs
    ITEM_EXTRACTION_ITEMS ||--o{ ITEM_EXTRACTION_JOBS : exact_job_input
    ITEM_EXTRACTION_JOBS ||--o{ EXTRACTION_JOB_ATTEMPTS : executions
    ITEM_EXTRACTIONS ||--o| DOCUMENT_EXTRACTION_RESULTS : legacy_metadata_compatibility
    EXTRACTION_JOB_ATTEMPTS ||--o{ PROVIDER_EXECUTION_EVIDENCE : request_and_response_events
    PROVIDER_EXECUTION_EVIDENCE o|--o{ PROVIDER_EXECUTION_EVIDENCE : response_to_request
    PROVIDER_EXECUTION_EVIDENCE o|--o{ EXTRACTION_RESULTS : unverified_evidence
    EXTRACTION_JOB_ATTEMPTS ||--o| EXTRACTION_RESULTS : accepted_result
    ITEM_EXTRACTIONS ||--o{ EXTRACTION_RESULTS : versions
    ITEM_EXTRACTIONS o|--o| EXTRACTION_RESULTS : current_pointer
    SPACE_ITEMS ||--o{ SPACE_ITEM_EXTRACTIONS : selects
    SAVED_ITEMS ||--o{ ITEM_EXTRACTION_HEADS : follow_latest
    ITEM_EXTRACTION_ITEMS o|--o{ ITEM_EXTRACTION_HEADS : desired_or_successful_binding
    ITEM_EXTRACTION_HEADS o|--o{ SPACE_ITEM_EXTRACTIONS : follows
    ITEM_EXTRACTION_ITEMS o|--o{ SPACE_ITEM_EXTRACTIONS : optional_pinned_binding
    EXTRACTION_RESULTS o|--o{ SPACE_ITEM_EXTRACTIONS : optional_pin
    SPACE_ITEMS ||--o{ SPACE_ITEM_ENRICHMENTS : contextual_analysis
    EXTRACTION_RESULTS ||--o{ SPACE_ITEM_ENRICHMENTS : based_on
    ITEM_EXTRACTION_ITEMS ||--o{ SPACE_ITEM_ENRICHMENTS : exact_item_version
    EXTRACTION_JOB_ATTEMPTS o|--o{ ANYAPI_REQUESTS : provider_calls
```

## After: provider domains and optional future retrieval

```mermaid
erDiagram
    APP_USERS ||--o{ CONNECTED_ACCOUNTS : owns
    CONNECTED_ACCOUNTS ||--o| CONNECTED_ACCOUNT_SECRETS : credentials
    CONNECTED_ACCOUNTS ||--o{ SYNC_SELECTIONS : selects
    CONNECTED_ACCOUNTS ||--o{ SYNC_STATES : legacy_mapping_retained
    CONNECTED_ACCOUNTS ||--o{ PROVIDER_SYNC_ROOTS : roots
    PROVIDER_SYNC_ROOTS ||--o{ PROVIDER_SYNCED_ITEMS : object_mapping
    PROVIDER_SYNC_ROOTS ||--o{ PROVIDER_SYNC_JOBS : sync_work
    SAVED_ITEMS o|--o{ SYNC_STATES : legacy_mapping
    SAVED_ITEMS o|--o{ PROVIDER_SYNCED_ITEMS : native_mapping
    IMPORTED_FOLDERS ||--o{ IMPORTED_FOLDER_ITEMS : contains
    SAVED_ITEMS ||--o{ IMPORTED_FOLDER_ITEMS : member
    SPACES ||--o{ SPACE_FOLDERS : attaches
    IMPORTED_FOLDERS ||--o{ SPACE_FOLDERS : attached
    SAVED_ITEMS ||--o| NOTION_IMPORTED_PAGES : provider_extension
    EXTRACTION_RESULTS ||--o{ CONTENT_CHUNKS : future_chunks
    CONTENT_CHUNKS ||--o{ CHUNK_EMBEDDINGS : future_vectors
    CONTENT_VERSIONS ||--o{ CONTENT_SEARCH_DOCUMENTS : future_index
```

`content_chunks`, `chunk_embeddings`, and `content_search_documents` are future-only proposals. The sync paths coexist until the equivalence gates in the architecture are met. `document_extraction_results` remains as a compatibility metadata row, and its JSON payload is cleared when the canonical `extraction_results` payload matches. Additional owner relationships and integration supporting tables are specified in the complete inventory rather than repeated as edges here. The current physical columns and keys are listed in [the post-refactor schema inventory](schema-after-032-036.md).

A provider-unverified or legacy-unverified version has no verified input manifest; a verified version has one. Provider execution evidence records the request and response as separate immutable events and is not an input manifest. A follow selection resolves the item head by the same owner, item, extraction type and recipe family; that edge is logical. Optional pin fields identify an exact binding and result. A verified result consumed via an equivalent binding may have been produced by a different item version; an unverified result is never reused across bindings.
