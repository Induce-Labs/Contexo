# FastAPI API reference

Base path: `/api/v1`. Protected endpoints require `Authorization: Bearer <Neon Auth JWT>`. The API derives the owner from the verified token; clients must not send an owner ID.

The interactive OpenAPI page is enabled for local development at `/docs`.

## Health and identity

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/health` | No | Liveness response. |
| GET | `/ready` | No | Checks database readiness. |
| GET | `/me` | Bearer | Returns verified identity and upserts the app profile. |

## Saved items, Recents, and search

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/items?limit=&offset=&category_id=&source_section=` | Bearer | Lists the caller's items, newest created first. |
| POST | `/items` | Bearer | Creates a classified item. Supports `title`, `source_url`, `extracted_text`, `indexed_text`, `mime_type`, `content_type_hint`, and `has_selected_text`. |
| GET | `/items/{item_id}` | Bearer | Reads one owned item. |
| PATCH | `/items/{item_id}` | Bearer | Renames an owned item with `{ "title": "..." }`. |
| DELETE | `/items/{item_id}` | Bearer | Deletes an owned item. |
| GET | `/recents?limit=&offset=` | Bearer | Lists the caller's explicit save/import activity, newest activity first. Rows with null `activity_at` are excluded. Background updates do not change `activity_at`. |
| GET | `/search?q=&limit=&offset=` | Bearer | Searches the caller's saved content. |

Item creation returns the classified item. Duplicate saves can return `409`; invalid requests return `422`.

## Categories and folders

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/categories` | Bearer | Lists predefined categories and item counts. |
| GET | `/categories/links/source-sections` | Bearer | Lists fixed Links source groups and counts. |
| GET | `/folders?category_id=&limit=&offset=` | Bearer | Lists owned folders in a category. |
| POST | `/folders` | Bearer | Creates a folder or subfolder with `category_id`, `name`, and optional `parent_folder_id`. |
| GET | `/folders/{folder_id}` | Bearer | Reads an owned folder. |
| GET | `/folders/{folder_id}/items` | Bearer | Lists items referenced by an owned folder. |
| POST | `/folders/{folder_id}/items` | Bearer | Adds `{ "item_id": "..." }` as a folder reference. |
| POST | `/folders/{folder_id}/move-item` | Bearer | Moves an item reference, optionally providing `from_folder_id`. |
| POST | `/folders/{folder_id}/uploads` | Bearer | Creates a classified upload record in a folder. |
| POST | `/uploads?filename=...&group=...` | Bearer | Stores and validates raw file bytes (up to 25 MiB) and creates a saved item. |
| GET | `/upload-formats` | Bearer | Lists file format folders and item counts. |
| GET | `/upload-formats/{group}/items` | Bearer | Lists items for one format. |
| GET | `/items/{item_id}/file-url` | Bearer | Returns a short-lived private download URL for the owner's uploaded file. |
| DELETE | `/folders/{folder_id}` | Bearer | Deletes an owned folder and its memberships; items remain. |

## Assets

| Method | Path | Auth | Purpose |
|---|---|---|---|
| POST | `/assets/upload-url` | Bearer | Creates an owned asset record and returns a presigned upload URL. |
| GET | `/assets` | Bearer | Lists the caller's assets. |
| GET | `/assets/{asset_id}/download-url` | Bearer | Returns a presigned download URL for an owned asset. |

## Connected accounts (current foundation)

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/connections` | Bearer | Lists the caller's connection metadata. |
| GET | `/connections/{connection_id}` | Bearer | Reads one owned connection. |
| POST | `/connections/{connection_id}/disconnect` | Bearer | Marks an owned connection disconnected and retains imported items. |
| GET | `/connections/{connection_id}/selections` | Bearer | Lists selections for an owned connection. |
| GET | `/connections/{connection_id}/resources` | Bearer | Lists direct children of an owned OneDrive folder; Google Drive uses the browser Picker and does not expose broad listing. |
| PUT | `/connections/{connection_id}/selections` | Bearer | Replaces this owned connection's selected file/folder scopes after provider-side resource validation. |
| POST | `/connections/{connection_id}/import` | Bearer | Imports currently selected resources in bounded batches and reports partial extraction/failures. |
| POST | `/connections/oauth/{provider}/start` | Bearer | Creates a user-bound, one-time OAuth attempt and returns the provider authorization URL. Supported provider slugs: `google-drive`, `onedrive`. |
| POST | `/connections/{connection_id}/google-onepick/start` | Bearer | Starts Google's top-level `drive.file` OnePick flow for the owned Google Drive connection; avoids embedded Picker third-party-cookie issues. |
| POST | `/connections/{connection_id}/picker-token` | Bearer | Returns a short-lived Google Drive access token for the inline Picker; response is `no-store` and ownership checked. |
| GET | `/connections/oauth/{provider}/callback` | Provider redirect | Consumes OAuth state, validates provider identity, stores encrypted tokens, and redirects to the Connections page. |

Provider credentials and short-lived OAuth PKCE state are encrypted by the API before storage; they are never included in API responses.

## Errors and access rules

Errors use `{ "error": { "code": "...", "message": "...", "details": {} } }`. Common statuses are `401` for missing or invalid authentication, `403` for an ownership violation, `404` for missing resources, `409` for duplicates, and `422` for invalid input. Unexpected production errors return a generic message.

Every protected query is owner-scoped. Folder membership changes require ownership of both the folder and item. Sync authorization requires an owned, connected account and an item within the selected scope. Provider tokens, secrets, and private item content must not be logged or returned to clients.
