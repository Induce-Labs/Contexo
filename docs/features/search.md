# Feature: Search and indexing

## Purpose

Search the signed-in user's saved items by title, source name, website, saved text, and page text captured at save time.

## Behaviour

- The header search box updates `/search?q=...` as you type (about 250ms debounce, `router.replace` so history is not filled). Clearing the box returns to the page you were on before searching (Categories by default). Enter still runs the search immediately.
- `GET /api/v1/search?q=` returns only rows with that user's `user_id`. Captured items, uploads, and any future synced rows live in `saved_items` and are all eligible. Provider connections themselves are not part of this feature.
- `GET /api/v1/recents` is a separate owner-scoped activity view. User saves and explicit imports set `activity_at`; background-discovered imports may leave it null and background updates must not change it.
- The index is a generated `search_vector` (GIN): title, `source_domain`, `source_section`, `indexed_text`, and `extracted_text` when that field is not an `http(s)` URL (preview image URLs stay out of the text index; text snippets stay in).
- Renames and other updates to those columns rebuild the vector in the same write. There is no background job, so a saved item is not dropped if indexing is partial.
- The extension stores up to 8,000 characters of visible page text in `indexed_text` on link saves. If that read fails, the save still stores the URL and title.
- PDF items without supplied body text are saved with `metadata.index_status = "partial"`. The title and source remain searchable. Contexo does not download remote PDF bytes.
- A query that PostgreSQL cannot parse returns 422 with the query text. The saved items are unchanged.

## API

`GET /api/v1/search?q={query}&limit=&offset=`

`POST /api/v1/items` accepts optional `indexed_text` (capped at 20,000 characters).

## Schema

`db/migrations/003_search_index.sql` adds `indexed_text` and replaces `search_vector`.

## Limitations

- Items saved before this change have no page-text excerpt until they are saved again. Titles and domains are searchable immediately after the migration.
- PDF body text is indexed only when the client sends `indexed_text`.
- Connected-app sync is not implemented here. Rows those syncs later write are included automatically.
