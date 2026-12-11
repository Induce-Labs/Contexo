# Feature: Categories, sources, and folders

> Current dashboard behavior: Images and Texts show all saved items directly. Links are grouped by source, and Other formats uses fixed format groups. The dashboard no longer offers custom folder creation; use Spaces to organize items. Existing folder records and associations are retained for compatibility. The Phase 1 details below describe the legacy folder implementation.

## Purpose

Implement Phase 1 content-format categories, automatic classification, Links source sections, custom folders/subfolders, uploads into folders, multi-folder item references, and manual drag-and-drop organisation.

## Behaviour

- Predefined categories: Links, Images/Screenshots, Texts, PDFs
- New items are auto-classified by URL/mime/text hint into category + content type. An Instagram photo post URL (`/p/{code}`) is stored as its own image item. An existing Links row with the same URL is not updated or removed. Reels (`/reel/` / `/reels/`) always stay Links even if a client sends `content_type_hint: "image"`.
- Links system source folders are fixed: LinkedIn, YouTube, X, Instagram, Websites, Others (shown as folders in the UI, not filter/section chrome)
- Unknown websites do **not** get their own folder; normal http(s) domains go to Websites, unparseable to Others
- Every category (Links, Images, Texts, PDFs) keeps a root **General** folder. Listing folders creates it if missing, even when the category is empty. Texts, Images, and PDFs attach unfiled items to General automatically. Links items stay in the system source folders and are not filed into General.
- Users can create custom folders and subfolders alongside General and system source folders. Creating another root folder named `General` is rejected.
- Custom folders show a top-right **⋯** menu with **Remove**. Confirming it calls `DELETE /api/v1/folders/{id}`. The folder (and its memberships) go away; the saved items themselves stay. The **General** folder and system source folders (LinkedIn, YouTube, and the rest) have no Remove action; deleting General is rejected by the API.
- Uploading into a folder creates a classified item and folder reference (custom folders only)
- An item can be referenced in multiple folders via `folder_items`
- Drag-and-drop from item cards onto custom folders adds/moves references
- Grid/List toggle remains shared via localStorage
- Category detail focuses on the Folders panel; create folder via the top-right **+** control (modal)
- Clicking a folder navigates to a dedicated page listing its items (`/categories/{id}/folders/{folderId}` or `/sources/{sourceId}` for Links system folders)
- Folder item lists return `extracted_text`; for Texts items the full saved selection is shown as the body (whitespace-preserved), with source domain/URL as secondary meta
- Folder item grids use equal cards in a row: a shared **16:9** media frame (`aspect-video`, `object-cover`) plus a wrapping caption. Captions are not clamped. The ⋯ menu sits on the top-right of the image so it does not cover the title. Profile photos, reels, images, texts, and PDFs all use that shell.
- Every item card shows a top-left format pill (`MediaBadge` via `itemFormatBadge`): **Reel**, **Post**, **Profile**, **Video**, **Link**, **Image**, **Text**, or **PDF**. Same chip style as the former Reel-only badge (semi-transparent dark, white text). Image cards use **Image** instead of a file-extension chip (JPG, etc.).
- X profile links (`https://x.com/{handle}`) show that account’s profile photo with `@username` below it. X’s default “See what’s happening” banner is not used as the photo. When the saved URL is not a `profile_images` file, `GET /api/x-profile?handle={username}` loads the real avatar from `pbs.twimg.com`.
- YouTube links show the stored thumbnail/preview (`extracted_text`, any `https://` image including channel avatars) with the title underneath.
- Other link items (Websites, LinkedIn posts/companies, Instagram posts-as-links, etc.) that store an `https://` preview URL in `extracted_text` use the same 16:9 image + title card. The image is cropped inside a fixed frame so a tall CDN file cannot push the title off the card. The title sits on the white bar under the image (up to two lines).
- Website links with no page preview show the site logo in that frame instead of the domain name. The logo comes from the page’s own icon when the extension stored one (SVG preferred over a small `.ico`). Otherwise the dashboard loads `GET /api/site-icon?domain={host}`, which reads the public homepage and redirects to the largest icon link (SVG, then apple-touch / fluid icon). The hostname must be a public site; private and loopback addresses are rejected. Google’s 32×32 favicon is not used. If the icon fails to load, the domain name is shown.
- Instagram reel URLs (`/reel/` / `/reels/`) show a **Reel** badge. Caption and optional cover come from `GET /api/instagram-reel-title?code={shortcode}` (oEmbed `title` + `thumbnail_url`). Blank titles, “Reel”, and “Instagram” are replaced when oEmbed returns a caption. The cover prefers the saved tile/poster; when missing or broken, the oEmbed thumbnail is used (proxied). The old `/p/{code}/media/?size=l` fallback is not used.
- Instagram profile URLs (`/{username}/`) show a 16:9 avatar crop + `@username`. The saved preview is used only when it looks like a profile pic; logos/`og:image` mismatches trigger `GET /api/instagram-profile?handle={username}` on dashboard load (and on image `onError`).
- LinkedIn profile URLs (`/in/{slug}/`) show a 16:9 avatar crop + name/`@slug` (`LinkedInProfileCard`). Extension page save stores the DOM avatar when available. Otherwise `GET /api/linkedin-profile?slug={slug}` reads public `og:image` (licdn host allowlist only; no cookie forwarding). LinkedIn often returns status 999 to bots; that lookup returns `{ photo: null }` and does not print an error on the folder. Card list markers are suppressed (`list-none`).
- Instagram CDN (`cdninstagram` / `fbcdn`) and LinkedIn CDN (`media.licdn.com` / `*.licdn.com`) images are shown through `GET /api/image-proxy` on the web app. The proxy only allows those https hosts and caps responses at 8 MB.
- Each saved item has a bottom-right **⋯** menu (`ItemActionsMenu`) with **Rename** and **Remove**. Image items also get **Download** in that menu (blob save; if CORS blocks, the original opens in a new tab). Rename edits the visible title (for reels, the oEmbed caption when the stored title is still a placeholder), not the Reel/Post badge. It calls `PATCH /api/v1/items/{id}` with `{ "title": "..." }` (1–500 characters, owner only). **Remove** opens an in-app confirm dialog (`ConfirmDialog`) that states the item is permanently deleted from the library and database, then calls `DELETE /api/v1/items/{id}` (Neon `DELETE FROM saved_items`; related `folder_items` rows cascade). Outside click and Escape close the menu.
- Custom folder **Remove** uses the same confirm dialog: the folder row is deleted from Neon (`DELETE FROM folders`); saved items are kept. Memberships go away via `ON DELETE CASCADE` on `folder_items`.
- Folder and source lists show **Select all** only. After it is used, each item shows a checkbox overlaid on the top-left of the card so the selection can be narrowed without changing card height. **Remove N** opens one confirm dialog for the selection, then calls the same delete endpoint once per item. If one delete fails, the ones that already succeeded stay deleted and the error names the items that did not. Clearing the selection hides the per-item checkboxes again.
- Clicking an item opens its source URL in a new tab (no in-app rich preview/editor panel in Phase 1)
- Texts and Images have no file-upload UI in the dashboard (extension capture); General receives saved selections/images. PDFs use General the same way when created.

## Locations

- Taxonomy (TS source of truth): `packages/contracts/src/taxonomy.ts` (Python mirror: `apps/api/app/services/taxonomy.py`)
- Classification: `apps/api/app/services/classification.py`
- Category hooks / link dedup: `apps/api/app/services/{category_hooks,link_dedup}.py`
- Items/folders services + routes: `apps/api/app/services/{items,folders}.py`, `apps/api/app/api/routes/{items,folders,categories}.py`
- Web workspace switch: `apps/web/src/components/category-workspace.tsx` → `components/categories/{links,images,texts,pdfs}/`
- Item cards: `apps/web/src/components/items/` (`ItemCardRouter`, `ItemActionsMenu`, `item-format-badge`, `shared/{CardCaption,MediaBadge,LinkMediaFrame}`, per-category folders)
- Category detail page: `apps/web/src/app/(dashboard)/categories/[categoryId]/page.tsx`
- Module ownership: [docs/architecture/category-modules.md](../architecture/category-modules.md)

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
