# Database entity relationships

These diagrams summarize the development-branch live model and the proposed target. Neon Auth's schema is external/managed and is shown only as the identity source.

## Current model

```mermaid
erDiagram
    AUTH_USER ||--o| PROFILE : "logical identity; TEXT key"
    CATEGORY ||--o{ SAVED_ITEMS : classifies
    CATEGORY ||--o{ FOLDERS : groups
    FOLDERS o|--o{ FOLDERS : parent_child
    FOLDERS ||--o{ FOLDER_ITEMS : contains
    SAVED_ITEMS ||--o{ FOLDER_ITEMS : referenced_by
    SAVED_ITEMS o|--o{ UPLOADED_ASSETS : has_asset
    SPACES ||--o{ SPACE_ITEMS : contains
    SAVED_ITEMS ||--o{ SPACE_ITEMS : included_in
    SPACE_ITEMS ||--o| SPACE_ITEM_EXTRACTIONS : progress
    ITEM_EXTRACTIONS o|--o{ SPACE_ITEM_EXTRACTIONS : shared_state
    SAVED_ITEMS ||--o{ ITEM_EXTRACTION_ITEMS : linked_to
    ITEM_EXTRACTIONS ||--o{ ITEM_EXTRACTION_ITEMS : reused_for
    ITEM_EXTRACTIONS ||--o{ ITEM_EXTRACTION_JOBS : queued_as
    ITEM_EXTRACTIONS ||--o| DOCUMENT_EXTRACTION_RESULTS : document_result
    ITEM_EXTRACTIONS o|--o{ ANYAPI_REQUESTS : billed_calls
    CONNECTED_ACCOUNTS ||--o| CONNECTED_ACCOUNT_SECRETS : credentials
    CONNECTED_ACCOUNTS ||--o{ SYNC_SELECTIONS : selects
    CONNECTED_ACCOUNTS ||--o{ SYNC_STATES : legacy_mapping
    SYNC_SELECTIONS o|--o{ SYNC_STATES : selected_object
    SAVED_ITEMS o|--o{ SYNC_STATES : mapped_item
    CONNECTED_ACCOUNTS ||--o{ PROVIDER_SYNC_ROOTS : roots
    PROVIDER_SYNC_ROOTS ||--o{ PROVIDER_SYNC_JOBS : queue
    PROVIDER_SYNC_ROOTS ||--o{ PROVIDER_SYNCED_ITEMS : maps
    SAVED_ITEMS o|--o{ PROVIDER_SYNCED_ITEMS : mapped_item
    IMPORTED_FOLDERS ||--o{ IMPORTED_FOLDER_ITEMS : contains
    SAVED_ITEMS ||--o{ IMPORTED_FOLDER_ITEMS : referenced_by
    SPACES ||--o{ SPACE_FOLDERS : attaches
    IMPORTED_FOLDERS ||--o{ SPACE_FOLDERS : attached_folder
    SAVED_ITEMS ||--o| NOTION_IMPORTED_PAGES : notion_payload
    SAVED_ITEMS o|--o{ NOTION_IMPORTED_PAGES : parent_page
    IMPORTED_FOLDERS o|--o{ IMPORT_SUGGESTIONS : suggested_folder
    SAVED_ITEMS o|--o{ IMPORT_SUGGESTIONS : suggested_item
```

**Current-model caveats:** the Auth-to-profile relation is logical, not a database FK. SPACE_ITEM_EXTRACTIONS duplicates the linked global extraction payload in populated rows. Document results are in a separate one-to-one table. SPACE_FOLDERS points only to imported provider folders, not Collection folders. IMPORT_SUGGESTIONS exists live but lacks source migration/code in this checkout.

## Proposed target

```mermaid
erDiagram
    CATEGORY ||--o{ SAVED_ITEMS : classifies
    SAVED_ITEMS ||--o{ UPLOADED_ASSETS : binary_reference
    FOLDERS ||--o{ FOLDER_ITEMS : contains
    SAVED_ITEMS ||--o{ FOLDER_ITEMS : referenced_by
    SPACES ||--o{ SPACE_ITEMS : contains
    SAVED_ITEMS ||--o{ SPACE_ITEMS : included_in
    SPACE_ITEMS ||--o| SPACE_ITEM_EXTRACTIONS : progress_view
    ITEM_EXTRACTIONS ||--o{ ITEM_EXTRACTION_ITEMS : reusable_link
    SAVED_ITEMS ||--o{ ITEM_EXTRACTION_ITEMS : input
    ITEM_EXTRACTIONS ||--o{ EXTRACTION_JOBS : attempts
    EXTRACTION_JOBS ||--o| EXTRACTION_RESULTS : produces
    SPACE_ITEMS ||--o| SPACE_ITEM_ENRICHMENTS : scoped_analysis
    CONNECTED_ACCOUNTS ||--o{ SYNC_SELECTIONS : selects
    CONNECTED_ACCOUNTS ||--o{ PROVIDER_SYNC_ROOTS : roots
    PROVIDER_SYNC_ROOTS ||--o{ PROVIDER_SYNC_JOBS : queue
    PROVIDER_SYNC_ROOTS ||--o{ PROVIDER_SYNCED_ITEMS : maps_external_ids
    IMPORTED_FOLDERS ||--o{ IMPORTED_FOLDER_ITEMS : contains
    SAVED_ITEMS ||--o{ IMPORTED_FOLDER_ITEMS : referenced_by
    SPACES ||--o{ SPACE_IMPORTED_FOLDERS : attaches
    IMPORTED_FOLDERS ||--o{ SPACE_IMPORTED_FOLDERS : attached_folder
```

The target diagram is intentionally logical: names, key types, and the exact job/result versioning columns must be approved before DDL. Legacy sync/import/OAuth tables remain until their owners and retirement criteria are verified.
