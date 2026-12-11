# Feature: Extension capture

## Purpose

Save the current webpage, selected text, or image URL from the browser extension into Contexo via FastAPI, with immediate success feedback. On X (Twitter), also save profiles and posts from the native more/share menus. Page saves enrich title and preview image by host (YouTube, X, LinkedIn, Instagram, Open Graph for other sites).

## Behaviour

- **Add to Contexo** (page right-click or popup Save page) creates a link item from the active tab. Enrichment by host:
  - **YouTube watch / Shorts** — oEmbed title + thumbnail (`extracted_text`), same as video right-click.
  - **YouTube channel / playlist** — canonical URL + title/avatar or cover from oEmbed when available, else Open Graph / DOM; preview stored in `extracted_text`.
  - **X profile** — `@handle` + avatar URL in `extracted_text` (Links → X).
  - **X status** — tweet body as a Texts item (status URL as source), same as share-menu save.
  - **LinkedIn profile** (`/in/{slug}/`) — canonical URL, display name, and avatar from visible DOM (preferred over generic `og:image`). Links → LinkedIn with square dashboard card.
  - **LinkedIn** (post / company / job) — title + preview from Open Graph or visible DOM (Links → LinkedIn).
  - **Instagram** — empty-space page save still uses Open Graph for the open URL. Grid tiles use the Instagram-only context menu below (posts → Images, reels → Links). Profile page save uses the header avatar, not a grid tile.
  - **Other http(s) pages** — `og:title` / `twitter:title` and `og:image` / `twitter:image` when present. If there is no preview image, the page icon is stored in `extracted_text` (SVG preferred, then the largest `apple-touch-icon` / `rel=icon`; `mask-icon` is skipped) so the dashboard can show a sharp logo.
- Enrichment failures are soft: the URL + best available title still save; only auth/API errors fail the action.
- Preview image URLs must be `http(s)`; they are stored in `extracted_text` (same convention as YouTube thumbs / X avatars). No separate thumbnail column.
- Visible page text (up to 8,000 characters) is stored in `indexed_text` for search. A failed text read does not block the save.
- **Save selection** creates a Texts item from the highlighted text and keeps the source URL.
- **Save image** creates an Images item from the right-clicked image’s `http(s)` URL (metadata URL only; no binary upload).
- On X, **Save profile to Contexo** creates a Links → X item. **Save tweet to Contexo** (share menu) stores the tweet text as a Texts item and keeps the status URL.
- On YouTube (watch + Shorts), right-click a `<video>` → **Add to Contexo** creates a Links → YouTube item (Chrome native video menu).
- Success message: **Added to Contexo**.
- Duplicate saves return a clear conflict error from the API; re-saving may upgrade a placeholder title or missing `https://` preview.

## Context menu save

Chrome right-click menus (MV3 `contextMenus`) are registered on install/startup:

- **Add to Contexo** — contexts: `page` only (not `link`, so linked images do not also show this item). Works when right-clicking empty space or gaps on the page with no selection.
- **Add to Contexo** — contexts: `selection` (uses `info.selectionText` plus tab URL/title)
- **Add image to Contexo** — contexts: `image` by default; on `x.com` / `twitter.com` and Pinterest also `link` because feed/photo clicks often hit a link overlay. On Pinterest the saved file is the `i.pinimg.com` image under the cursor (feed thumbs `/236x/` / `/474x/` rewritten to `/736x/`).
- **Add to Contexo** — contexts: `video`, limited to YouTube hosts via `documentUrlPatterns` (same native browser menu as other clippers). Saves a link (`content_type_hint: "link"` → Links → YouTube). Feed/preview videos use the link under the cursor (`linkUrl` or the content script’s last right-clicked `/watch` or `/shorts` URL), not the homepage tab URL. The saved title comes from YouTube oEmbed (`https://www.youtube.com/oembed`), not the tab title. The thumbnail URL (`i.ytimg.com`) is stored in `extracted_text` and shown on the YouTube folder card. Re-saving a link whose title is still “YouTube” or the raw URL replaces that title and fills in a missing thumbnail. Duplicate saves show success (already saved) instead of a red badge. Helpers: `apps/extension/src/shared/youtube.ts`.
- **Add image to Contexo** / **Add to Contexo** — contexts: `link`, `image`, `video`, limited to Instagram hosts via `documentUrlPatterns`. Profile grid tiles wrap reels/photos in `<a>`, so the page menu never fires. Hovering a photo post (`/p/` or `/{user}/p/`) or a static image enables **Add image to Contexo** and hides the other Instagram item, so the menu names the image save. Reels and other Instagram links keep **Add to Contexo**. On click:
  - A **reel** tile (`/reel/`, `/{user}/reel/`, `/reels/{code}/`, a Clip/Reel icon, the profile Reels tab, or a `/p/{code}` tile that contains `<video>`) → Links → Instagram only, always with canonical `https://www.instagram.com/reel/{code}/`. The photo in a grid cell is often a sibling of the link, not inside it; the click target is matched to the smallest media link under the cursor. Title is `Reel`. Cover is that tile’s image. CDN-only image fallback is not used (that path was filing reels under Images). The API forces `content_type=link` for `/reel/` URLs even if `content_type_hint=image`. When no cover was stored, the dashboard uses oEmbed `thumbnail_url` from `GET /api/instagram-reel-title`.
  - A **profile** page (`/{username}/`, including the Reels or Tagged tab) → Links → Instagram. The saved link stays that profile. The username is the handle shown in the profile column (`main` heading), and the photo is the large “profile picture” image in that column. The logged-in account’s nav avatar and grid posts are not used. Saving the same profile again updates the username and photo.
  - A **photo** tile or open post (`/p/` or `/{user}/p/` without video) → **Images** only, even if the CDN file URL cannot be read. `source_url` is the post (click opens that post). The picture URL, when found on the tile, is stored in `extracted_text` and shown on the card. Title is the photo caption, or `Post`. The API also classifies an Instagram `/p/` link as an image, so a long caption cannot leave the post in Links. Titles are shortened to 500 characters. `source_url` accepts up to 65536 characters so a long CDN file URL is not rejected with 422.
  - Target URL comes from `linkUrl`, the content-script tile cache, or (for reels) the open tab reel URL — never CDN-only for reel clicks.
  - Content script caches the last Instagram media target (`GET_LAST_INSTAGRAM_TARGET`). Helpers: `apps/extension/src/shared/instagram.ts`.
  - The generic **Add image to Contexo** item is disabled on Instagram tabs so two Contexo rows do not appear.
  - The dashboard loads Instagram and LinkedIn CDN files through `GET /api/image-proxy`.

When Chrome does not provide `srcUrl` (X / Instagram overlay case), the content script supplies the last `http(s)` image under the right-click (`GET_LAST_CONTEXT_IMAGE` / Instagram target image).

Chrome collapses multiple matching extension items into a parent “Contexo” submenu. Contexts stay mutually exclusive on non-X sites so image right-click shows only **Add image to Contexo**.

Requires a stored JWT (same as popup). If missing, opens the extension sign-in tab. Feedback uses the action badge because there is no popup for context-menu clicks.

## X native menus

Content script module `apps/extension/src/content/x-menus.ts` (only when the page host is X/Twitter):

- Listens for clicks on `[data-testid="caret"]` (post more) and `[data-testid="share"]`.
- When `[role="menu"]` appears and X has rendered its own rows, injects one `role="menuitem"` marked `data-contexo-menu-item`:
  - photo menu (“Copy photo link” / “Post Photo”) → **Save image to Contexo** (tweet media URL, Images category)
  - profile header ⋯ (“Copy link to profile” / “About this account”) → **Add profile to Contexo** (`https://x.com/{handle}`, Links → X). The profile photo URL is stored with the item so the dashboard shows the photo with `@username` underneath.
  - post more → **Save profile to Contexo** (author `https://x.com/{handle}`)
  - share (“Copy link” / “Share post via…”) → **Save tweet to Contexo** (tweet text stored as a Texts item, status URL kept as the source)
- Saves via worker `SAVE_LINK` → `POST /api/v1/items` with `content_type_hint: "link"` (classified into Links → X).

If X removes those `data-testid`s, injection is skipped (no speculative scraper).

Save runs on `pointerdown`/`mousedown` (X closes the menu before `click`). A short on-page notice shows success or the API error. Duplicate saves (`409`) are treated as already saved, not a failure badge.

## Capture reliability

- Content script caches the last non-empty selection because opening the popup often clears `window.getSelection()`.
- Content script caches the last right-clicked image URL for X overlays.
- Page capture returns Open Graph / site-specific fields (`enrichedTitle`, `previewImageUrl`, optional `pageText`, `enricher`).
- If the content script is missing (common after reloading the unpacked extension), the service worker falls back to `chrome.scripting.executeScript` on the active tab for page capture (Open Graph only in the fallback path).
- Selection title is truncated for listing convenience; full text is stored in `extracted_text`.

## Locations

- Content script: `apps/extension/src/content/main.iife.ts` (CRXJS IIFE — no Vite HMR client on host pages)
- X menus: `apps/extension/src/content/x-menus.ts`
- Shared helpers: `apps/extension/src/shared/{youtube,linkedin,instagram,x,page-meta}.ts`
- Service worker save/capture/context menus: `apps/extension/src/background/service-worker.ts`
- Popup actions: `apps/extension/src/popup/Popup.tsx`
- Popup styles: `apps/extension/src/popup/popup.css` — light palette and pill controls match the web dashboard (`#f6f4f3` canvas, `#111111` primary, lavender accent soft for secondary hover)
- Manifest permission: `contextMenus` in `apps/extension/manifest.config.ts`
- API: `POST /api/v1/items`

## Configuration

- No new environment variables. Uses existing extension API base URL and auth JWT storage.

## Security notes

- Only `http(s)` preview/image URLs are stored; `data:` / `blob:` are rejected.
- Enrichers read the open tab’s DOM/meta only; they do not execute page-provided scripts or call third-party APIs except YouTube oEmbed.
- No secrets in client logs; enrichment logs use structured fields (`enricher`, `sourceUrl`, `hasPreview`).

## Dev notes: `chrome-extension://invalid/`

CRXJS’s `vite` (HMR) content-script loader injects Vite’s client into every matched page. After **Reload** on `chrome://extensions`, that client keeps fetching with a dead extension ID and floods the console with `GET chrome-extension://invalid/ net::ERR_FAILED` (often hundreds of lines on SPAs like LinkedIn).

Contexo avoids that by:
1. Declaring the content script as `main.iife.ts` (standalone IIFE, imports inlined)
2. Using `vite build --watch` for `npm run dev:extension` so Chrome loads `src/content/main.iife.js` with **no** HMR loader (`npm run dev:hmr` still uses Vite serve if you need popup HMR)

After changing the unpacked extension: **Reload** on `chrome://extensions`, then hard-refresh open tabs (or close and reopen them).

## Known limitations

- Restricted pages (`chrome://`, Web Store, etc.) cannot be captured.
- After reloading the extension, select text once more before Save selection if the previous highlight was made before injection.
- `data:` / `blob:` image sources cannot be saved; only remote `http(s)` image URLs.
- Image bytes are not downloaded to object storage in this flow.
- Screenshots / visible-tab capture are out of scope.
- Native OS “Share to Contexo” outside Chrome is out of scope.
- LinkedIn / Instagram do not inject into site-native ⋯ menus; Instagram uses Chrome context menus on link/image/video tiles.
- LinkedIn / Instagram DOM selectors may need updates when those sites change markup; Open Graph is the primary fallback for non-profile pages. Profile avatars prefer DOM over `og:image`.
- Server-side LinkedIn profile enrich (`/api/linkedin-profile`) only reads the public page; authenticated LinkedIn cookie forwarding is out of scope.
- Already-saved CDN-only Image rows from older reel mis-saves are not auto-migrated to Links.
- Instagram `blob:` / `data:` image sources cannot be saved as Images; only remote `http(s)` CDN URLs.
- X menu injection depends on current X DOM `data-testid`s and may need updates when X changes markup.
- IIFE content scripts do not hot-reload in place; refresh the tab after content-script changes.
- `extracted_text` is overloaded (snippet text vs preview image URL); dashboard distinguishes by `content_type` and whether the value is an `https://` URL.
