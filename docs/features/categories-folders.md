# Feature: Categories, sources, and folders

## Purpose

Implement Phase 1 content-format categories, automatic classification, Links source sections, custom folders/subfolders, uploads into folders, multi-folder item references, and manual drag-and-drop organisation.

## Behaviour

- Predefined categories: Links, Images/Screenshots, Texts, PDFs
- New items are auto-classified by URL/mime/text hint into category + content type
- Links system source folders are fixed: LinkedIn, YouTube, X, Instagram, Websites, Others (shown as folders in the UI, not filter/section chrome)
- Unknown websites do **not** get their own folder; normal http(s) domains go to Websites, unparseable to Others
- Texts: a per-user **General** folder is created only after the first text item exists; new/orphan text items are attached there automatically
- Images: same **General** folder pattern — created after the first image item; new/orphan image items are attached automatically
- Users can create custom folders and subfolders alongside system source folders
- Uploading into a folder creates a classified item and folder reference (custom folders only)
- An item can be referenced in multiple folders via `folder_items`
- Drag-and-drop from item cards onto custom folders adds/moves references
- Grid/List toggle remains shared via localStorage
- Category detail focuses on the Folders panel; create folder via the top-right **+** control (modal)
- Clicking a folder navigates to a dedicated page listing its items (`/categories/{id}/folders/{folderId}` or `/sources/{sourceId}` for Links system folders)
- Folder item lists return `extracted_text`; for Texts items the full saved selection is shown as the body (whitespace-preserved), with source domain/URL as secondary meta
- Images folder listings use a **3-column** grid (`1` / `2` / `3` columns by breakpoint) of equal landscape cards (`aspect-[4/3]`, `object-cover`) from `source_url`; display size is viewing-only
- X profile links (`https://x.com/{handle}`) show the saved profile photo with `@username` below it. Profiles saved before the photo was captured show the username initial until saved again.
- YouTube links show the stored thumbnail (`extracted_text`) with the video title underneath. Other link cards use the same 16:9 block plus a title row, with the site domain in the block and no thumbnail.
- Image cards include **Download**, which fetches the original remote `source_url` (blob save); if CORS blocks the fetch, the original opens in a new tab
- Clicking an item opens its source URL in a new tab (no in-app rich preview/editor panel in Phase 1)
- Texts and Images have no file-upload UI in the dashboard (extension capture); General folders receive saved selections/images

## Locations

- Classification: `apps/api/app/services/classification.py`
- Items/folders services + routes: `apps/api/app/services/{items,folders}.py`, `apps/api/app/api/routes/{items,folders,categories}.py`
- Web workspace UI: `apps/web/src/components/category-workspace.tsx`
- Category detail page: `apps/web/src/app/(dashboard)/categories/[categoryId]/page.tsx`

## API endpoints

| Method | Path | Auth | Notes |
|--------|------|------|-------|
| GET | `/api/v1/categories` | Bearer | Predefined categories + owner item counts |
| GET | `/api/v1/categories/links/source-sections` | Bearer | Fixed sections + counts |
| POST | `/api/v1/items` | Bearer | Create with auto-classification |
| GET | `/api/v1/items?category_id=&source_section=` | Bearer | Filtered list |
| POST | `/api/v1/folders` | Bearer | Create folder/subfolder |
| GET | `/api/v1/folders?category_id=` | Bearer | List folders |
| POST | `/api/v1/folders/{id}/items` | Bearer | Add multi-folder reference |
| POST | `/api/v1/folders/{id}/move-item` | Bearer | Move reference between folders |
| POST | `/api/v1/folders/{id}/uploads` | Bearer | Classify + add into folder |

## Known limitations

- Upload-into-folder currently stores classified item metadata; binary object upload still uses assets endpoints
- Drag-and-drop is HTML5 DnD in the category workspace (not a full kanban library)
- Category landing cards still use static preview labels except Texts (cleared); live card counts are not wired yet
- Selecting a Links system source folder does not yet list its items in the Folders panel (counts come from source-section API)
