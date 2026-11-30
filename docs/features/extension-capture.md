# Feature: Extension capture

## Purpose

Save the current webpage, selected text, or image URL from the browser extension into Contexo via FastAPI, with immediate success feedback. On X (Twitter), also save profiles and posts from the native more/share menus.

## Behaviour

- **Save page** creates a link item from the active tab title/URL. On an open YouTube watch or Shorts page it stores the oEmbed video title and thumbnail, same as the video right-click save. Other pages store the link and page title only (no thumbnail).
- **Save selection** creates a Texts item from the highlighted text and keeps the source URL.
- **Save image** creates an Images item from the right-clicked image’s `http(s)` URL (metadata URL only; no binary upload).
- On X, **Save profile to Contexo** creates a Links → X item. **Save tweet to Contexo** (share menu) stores the tweet text as a Texts item and keeps the status URL.
- On YouTube (watch + Shorts), right-click a `<video>` → **Add to Contexo** creates a Links → YouTube item (Chrome native video menu).
- Success message: **Added to Contexo**.
- Duplicate saves return a clear conflict error from the API.

## Context menu save

Chrome right-click menus (MV3 `contextMenus`) are registered on install/startup:

- **Save page to Contexo** — contexts: `page` only (not `link`, so linked images do not also show this item)
- **Add to Contexo** — contexts: `selection` (uses `info.selectionText` plus tab URL/title)
- **Add image to Contexo** — contexts: `image` by default; on `x.com` / `twitter.com` also `link` because photo clicks often hit a link overlay
- **Add to Contexo** — contexts: `video`, limited to YouTube hosts via `documentUrlPatterns` (same native browser menu as other clippers). Saves a link (`content_type_hint: "link"` → Links → YouTube). Feed/preview videos use the link under the cursor (`linkUrl` or the content script’s last right-clicked `/watch` or `/shorts` URL), not the homepage tab URL. The saved title comes from YouTube oEmbed (`https://www.youtube.com/oembed`), not the tab title. The thumbnail URL (`i.ytimg.com`) is stored in `extracted_text` and shown on the YouTube folder card. Re-saving a link whose title is still “YouTube” or the raw URL replaces that title and fills in a missing thumbnail. Duplicate saves show success (already saved) instead of a red badge. Helpers: `apps/extension/src/shared/youtube.ts`.

When Chrome does not provide `srcUrl` (X overlay case), the content script supplies the last `http(s)` image under the right-click (`GET_LAST_CONTEXT_IMAGE`).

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
- If the content script is missing (common after reloading the unpacked extension), the service worker falls back to `chrome.scripting.executeScript` on the active tab for page capture.
- Selection title is truncated for listing convenience; full text is stored in `extracted_text`.

## Locations

- Content script: `apps/extension/src/content/main.iife.ts` (CRXJS IIFE — no Vite HMR client on host pages)
- X menus: `apps/extension/src/content/x-menus.ts`
- YouTube URL helpers: `apps/extension/src/shared/youtube.ts`
- Service worker save/capture/context menus: `apps/extension/src/background/service-worker.ts`
- Popup actions: `apps/extension/src/popup/Popup.tsx`
- Manifest permission: `contextMenus` in `apps/extension/manifest.config.ts`
- API: `POST /api/v1/items`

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
- X menu injection depends on current X DOM `data-testid`s and may need updates when X changes markup.
- IIFE content scripts do not hot-reload in place; refresh the tab after content-script changes.
