/**
 * Manifest V3 service worker.
 * Extension-first auth (tab handoff), capture messaging, and FastAPI saves.
 */

import { createSavedItem, fetchMe } from "../lib/api";
import { getWebAppOrigin } from "../lib/config";
import {
  TOKEN_STORAGE_KEY,
  USER_STORAGE_KEY,
  type ConnectedUser,
  type ExtensionAuthMessage,
  type ExtensionRequest,
  type ExtensionResponse,
  type PageCapturePayload,
} from "../shared/messages";
import { normalizeYouTubeWatchUrl, YOUTUBE_DOCUMENT_URL_PATTERNS } from "../shared/youtube";

const SILENT_REFRESH_TIMEOUT_MS = 15_000;
const REFRESH_SESSION_ERROR =
  "Could not refresh session. Open the dashboard or use Reconnect in the popup.";

type ApiError = Error & { status?: number; code?: string };

function isJwtAccessToken(value: string): boolean {
  const parts = value.split(".");
  return parts.length === 3 && parts.every((part) => part.length > 0);
}

function isConnectedUser(value: unknown): value is ConnectedUser {
  if (!value || typeof value !== "object") {
    return false;
  }
  const record = value as Record<string, unknown>;
  return typeof record.user_id === "string" && record.user_id.length > 0;
}

function isUnauthorizedError(error: unknown): boolean {
  return error instanceof Error && (error as ApiError).status === 401;
}

function isConflictError(error: unknown): boolean {
  return error instanceof Error && (error as ApiError).code === "conflict";
}

/** Duplicates are a successful save from the user's point of view. */
function alreadySavedMessage(error: unknown): string | null {
  if (!isConflictError(error)) {
    return null;
  }
  return error instanceof Error && error.message
    ? error.message
    : "Already saved in Contexo";
}

function isAllowedWebOrigin(origin: string | undefined): boolean {
  if (!origin) {
    return false;
  }
  const allowed = new Set([getWebAppOrigin(), "https://contexo-seven.vercel.app"]);
  return allowed.has(origin);
}

async function readStoredAuth(): Promise<{
  token: string | null;
  user: ConnectedUser | null;
}> {
  const result = await chrome.storage.local.get([TOKEN_STORAGE_KEY, USER_STORAGE_KEY]);
  const rawToken = result[TOKEN_STORAGE_KEY];
  const token = typeof rawToken === "string" && rawToken.length > 0 ? rawToken : null;
  const user = isConnectedUser(result[USER_STORAGE_KEY]) ? result[USER_STORAGE_KEY] : null;
  return { token, user };
}

async function storeAccessToken(token: string): Promise<ConnectedUser> {
  if (!isJwtAccessToken(token)) {
    throw new Error("Sign-in did not return a JWT access token.");
  }
  const me = await fetchMe(token);
  await chrome.storage.local.set({
    [TOKEN_STORAGE_KEY]: token,
    [USER_STORAGE_KEY]: me,
  });
  return me;
}

async function getAccessToken(): Promise<string> {
  const { token } = await readStoredAuth();
  if (!token) {
    throw new Error("Sign in to Contexo before saving.");
  }
  return token;
}

type RefreshWaiter = {
  resolve: (ok: boolean) => void;
  timeoutId: ReturnType<typeof setTimeout>;
};

let refreshWaiter: RefreshWaiter | null = null;
let refreshInFlight: Promise<boolean> | null = null;

function settleRefreshWaiter(ok: boolean): void {
  if (!refreshWaiter) {
    return;
  }
  clearTimeout(refreshWaiter.timeoutId);
  const { resolve } = refreshWaiter;
  refreshWaiter = null;
  resolve(ok);
}

async function refreshAccessToken(): Promise<boolean> {
  if (refreshInFlight) {
    return refreshInFlight;
  }

  refreshInFlight = (async () => {
    const authUrl = new URL("/auth/extension", getWebAppOrigin());
    authUrl.searchParams.set("extension_id", chrome.runtime.id);
    authUrl.searchParams.set("silent", "1");

    const tab = await chrome.tabs.create({ url: authUrl.toString(), active: false });
    const tabId = tab.id;

    const ok = await new Promise<boolean>((resolve) => {
      const timeoutId = setTimeout(() => {
        settleRefreshWaiter(false);
      }, SILENT_REFRESH_TIMEOUT_MS);
      refreshWaiter = { resolve, timeoutId };
    });

    if (tabId !== undefined) {
      try {
        await chrome.tabs.remove(tabId);
      } catch {
        // Tab may already have closed itself after silent handoff.
      }
    }

    return ok;
  })().finally(() => {
    refreshInFlight = null;
  });

  return refreshInFlight;
}

async function beginSignIn(): Promise<string> {
  const authUrl = new URL("/auth/extension", getWebAppOrigin());
  authUrl.searchParams.set("extension_id", chrome.runtime.id);
  await chrome.tabs.create({ url: authUrl.toString(), active: true });
  return "Finish signing in in the browser tab, then reopen this popup.";
}

async function signOut(): Promise<void> {
  await chrome.storage.local.remove([TOKEN_STORAGE_KEY, USER_STORAGE_KEY]);
}

async function openDashboard(): Promise<void> {
  await chrome.tabs.create({
    url: `${getWebAppOrigin()}/categories`,
    active: true,
  });
}

async function getAuthState(): Promise<ConnectedUser | null> {
  const { token, user: cached } = await readStoredAuth();
  if (!token && !cached) {
    return null;
  }

  if (token && isJwtAccessToken(token)) {
    try {
      const me = await fetchMe(token);
      await chrome.storage.local.set({ [USER_STORAGE_KEY]: me });
      return me;
    } catch (error) {
      if (isUnauthorizedError(error)) {
        try {
          const refreshed = await refreshAccessToken();
          if (refreshed) {
            const freshToken = await getAccessToken();
            const me = await fetchMe(freshToken);
            await chrome.storage.local.set({ [USER_STORAGE_KEY]: me });
            return me;
          }
        } catch {
          // Stay signed in with the cached user.
        }
      }
    }
  }

  if (cached) {
    return cached;
  }

  return { user_id: "signed-in", email: null, name: null };
}

async function withFreshAccessToken<T>(run: (token: string) => Promise<T>): Promise<T> {
  const token = await ensureSignedInOrPrompt();
  try {
    return await run(token);
  } catch (error) {
    if (!isUnauthorizedError(error)) {
      throw error;
    }
    const refreshed = await refreshAccessToken();
    if (!refreshed) {
      throw new Error(REFRESH_SESSION_ERROR);
    }
    return run(await getAccessToken());
  }
}

async function getActiveTabId(): Promise<number> {
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  const tab = tabs[0];
  if (!tab?.id) {
    throw new Error("No active tab available to capture.");
  }
  if (!tab.url || !(tab.url.startsWith("http://") || tab.url.startsWith("https://"))) {
    throw new Error("Open a normal webpage (http/https) to save content.");
  }
  return tab.id;
}

function installSelectionCacheInPage(): void {
  const w = globalThis as typeof globalThis & {
    __contexoSelectionHooked?: boolean;
    __contexoLastSelection?: string;
  };
  if (w.__contexoSelectionHooked) {
    return;
  }
  w.__contexoSelectionHooked = true;
  const remember = () => {
    const selectedText = window.getSelection()?.toString().trim() ?? "";
    if (selectedText) {
      w.__contexoLastSelection = selectedText;
    }
  };
  document.addEventListener("selectionchange", remember);
  document.addEventListener("mouseup", remember);
  remember();
}

function readPageCaptureFromPage(): PageCapturePayload {
  const w = globalThis as typeof globalThis & { __contexoLastSelection?: string };
  const liveSelection = window.getSelection()?.toString().trim() ?? "";
  return {
    title: document.title || window.location.href,
    sourceUrl: window.location.href,
    selectedText: liveSelection || w.__contexoLastSelection || "",
  };
}

async function captureViaScripting(tabId: number): Promise<PageCapturePayload> {
  await chrome.scripting.executeScript({
    target: { tabId },
    func: installSelectionCacheInPage,
  });
  const results = await chrome.scripting.executeScript({
    target: { tabId },
    func: readPageCaptureFromPage,
  });
  const payload = results[0]?.result;
  if (!payload || typeof payload.sourceUrl !== "string") {
    throw new Error("Could not read the active page. Reload the tab and try again.");
  }
  return payload;
}

async function requestPageCapture(tabId: number): Promise<PageCapturePayload> {
  try {
    const response = (await chrome.tabs.sendMessage(tabId, {
      type: "GET_PAGE_CAPTURE",
    })) as ExtensionResponse;
    if (response?.ok === true && "data" in response) {
      return response.data;
    }
    if (response && response.ok === false) {
      throw new Error(response.error);
    }
  } catch {
    // Content script missing is common after extension reload; use scripting fallback.
  }

  return captureViaScripting(tabId);
}

async function ensureCaptureReady(): Promise<string> {
  const tabId = await getActiveTabId();
  await chrome.scripting.executeScript({
    target: { tabId },
    func: installSelectionCacheInPage,
  });
  return "Ready to capture.";
}

const CONTEXT_MENU_SAVE_PAGE = "contexo-save-page";
const CONTEXT_MENU_SAVE_SELECTION = "contexo-save-selection";
const CONTEXT_MENU_SAVE_IMAGE = "contexo-save-image";
const CONTEXT_MENU_SAVE_YOUTUBE_VIDEO = "contexo-save-youtube-video";

function isXTabUrl(url: string | undefined): boolean {
  if (!url) {
    return false;
  }
  try {
    const host = new URL(url).hostname.toLowerCase();
    return (
      host === "x.com" ||
      host === "twitter.com" ||
      host === "mobile.twitter.com" ||
      host.endsWith(".x.com") ||
      host.endsWith(".twitter.com")
    );
  } catch {
    return false;
  }
}

function shortTitleFromText(text: string): string {
  const trimmed = text.trim();
  if (trimmed.length <= 80) {
    return trimmed;
  }
  return `${trimmed.slice(0, 77)}...`;
}

function titleFromImageUrl(srcUrl: string, pageTitle?: string): string {
  try {
    const pathname = new URL(srcUrl).pathname;
    const segment = pathname.split("/").filter(Boolean).pop();
    if (segment) {
      const decoded = decodeURIComponent(segment);
      if (decoded.length <= 120) {
        return decoded;
      }
      return `${decoded.slice(0, 117)}...`;
    }
  } catch {
    // Fall through to page title / default.
  }
  const trimmedPage = pageTitle?.trim();
  if (trimmedPage) {
    return trimmedPage.length <= 80 ? trimmedPage : `${trimmedPage.slice(0, 77)}...`;
  }
  return "Image";
}

async function flashBadge(text: string, clearAfterMs = 2500): Promise<void> {
  await chrome.action.setBadgeText({ text });
  await chrome.action.setBadgeBackgroundColor({ color: text === "!" ? "#B91C1C" : "#4B5563" });
  setTimeout(() => {
    void chrome.action.setBadgeText({ text: "" });
  }, clearAfterMs);
}

async function ensureSignedInOrPrompt(): Promise<string> {
  try {
    return await getAccessToken();
  } catch {
    await beginSignIn();
    throw new Error("Sign in to Contexo before saving.");
  }
}

async function savePageFromTab(tabId: number, sourceUrlOverride?: string): Promise<string> {
  const page = await requestPageCapture(tabId);
  const sourceUrl = sourceUrlOverride || page.sourceUrl;
  const youtubeUrl = normalizeYouTubeWatchUrl(sourceUrl);
  if (youtubeUrl) {
    const details = await fetchYouTubeDetails(youtubeUrl);
    const title = details.title || youtubeTitleFromTab(page.title) || "YouTube video";
    return saveLinkUrl(youtubeUrl, title, details.thumbnailUrl ?? undefined);
  }
  try {
    await withFreshAccessToken((token) =>
      createSavedItem(token, {
        title: page.title,
        source_url: sourceUrl,
        content_type_hint: "link",
      }),
    );
  } catch (error) {
    const already = alreadySavedMessage(error);
    if (already) {
      return already;
    }
    throw error;
  }
  return "Added to Contexo";
}

async function saveSelectionText(
  tabId: number,
  selectedText: string,
  sourceUrl?: string,
): Promise<string> {
  const trimmed = selectedText.trim();
  if (!trimmed) {
    throw new Error("Select text on the page first, then save the selection.");
  }
  let pageSourceUrl = sourceUrl;
  try {
    const page = await requestPageCapture(tabId);
    pageSourceUrl = pageSourceUrl || page.sourceUrl;
  } catch {
    // Context-menu selectionText is enough; page capture is best-effort for URL.
  }
  try {
    await withFreshAccessToken((token) =>
      createSavedItem(token, {
        title: shortTitleFromText(trimmed),
        source_url: pageSourceUrl ?? null,
        extracted_text: trimmed,
        content_type_hint: "text",
        has_selected_text: true,
      }),
    );
  } catch (error) {
    const already = alreadySavedMessage(error);
    if (already) {
      return already;
    }
    throw error;
  }
  return "Added to Contexo";
}

async function saveImageFromSrcUrl(srcUrl: string, tabId: number): Promise<string> {
  if (!(srcUrl.startsWith("http://") || srcUrl.startsWith("https://"))) {
    throw new Error("Only http(s) image URLs can be saved. Data or blob images are not supported.");
  }
  let pageTitle: string | undefined;
  try {
    const page = await requestPageCapture(tabId);
    pageTitle = page.title;
  } catch {
    // Title is best-effort; srcUrl is enough to save.
  }
  try {
    await withFreshAccessToken((token) =>
      createSavedItem(token, {
        title: titleFromImageUrl(srcUrl, pageTitle),
        source_url: srcUrl,
        content_type_hint: "image",
      }),
    );
  } catch (error) {
    const already = alreadySavedMessage(error);
    if (already) {
      return already;
    }
    throw error;
  }
  return "Added to Contexo";
}

async function saveTweetText(sourceUrl: string, extractedText: string, title?: string): Promise<string> {
  if (!(sourceUrl.startsWith("http://") || sourceUrl.startsWith("https://"))) {
    throw new Error("Only http(s) URLs can be saved.");
  }
  const text = extractedText.trim();
  if (!text) {
    throw new Error("This tweet has no text to save.");
  }
  try {
    await withFreshAccessToken((token) =>
      createSavedItem(token, {
        title: title?.trim() || text.slice(0, 80),
        source_url: sourceUrl,
        extracted_text: text,
        content_type_hint: "text",
        has_selected_text: true,
      }),
    );
  } catch (error) {
    const already = alreadySavedMessage(error);
    if (already) {
      return already;
    }
    throw error;
  }
  return "Added to Contexo";
}

async function saveLinkUrl(sourceUrl: string, title?: string, avatarUrl?: string): Promise<string> {
  if (!(sourceUrl.startsWith("http://") || sourceUrl.startsWith("https://"))) {
    throw new Error("Only http(s) URLs can be saved.");
  }
  const avatar =
    typeof avatarUrl === "string" &&
    (avatarUrl.startsWith("http://") || avatarUrl.startsWith("https://"))
      ? avatarUrl
      : undefined;
  try {
    await withFreshAccessToken((token) =>
      createSavedItem(token, {
        title: title?.trim() || sourceUrl,
        source_url: sourceUrl,
        extracted_text: avatar ?? null,
        content_type_hint: "link",
      }),
    );
  } catch (error) {
    const already = alreadySavedMessage(error);
    if (already) {
      return already;
    }
    throw error;
  }
  return "Added to Contexo";
}

function youtubeTitleFromTab(tabTitle?: string): string | null {
  const raw = tabTitle?.trim();
  if (!raw) {
    return null;
  }
  const stripped = raw.replace(/\s*[-–]\s*YouTube\s*$/i, "").trim();
  if (!stripped || /^youtube$/i.test(stripped)) {
    return null;
  }
  return stripped;
}

function normalizeCandidate(candidate: string | undefined): string | null {
  if (typeof candidate !== "string" || !candidate.startsWith("http")) {
    return null;
  }
  return normalizeYouTubeWatchUrl(candidate);
}

async function requestLastYouTubeTarget(
  tabId: number,
): Promise<{ url: string | null; title: string | null }> {
  try {
    const response = (await chrome.tabs.sendMessage(tabId, {
      type: "GET_LAST_YOUTUBE_URL",
    })) as ExtensionResponse;
    if (response?.ok === true && "youtubeUrl" in response) {
      const url = typeof response.youtubeUrl === "string" ? normalizeYouTubeWatchUrl(response.youtubeUrl) : null;
      const title =
        "youtubeTitle" in response && typeof response.youtubeTitle === "string"
          ? response.youtubeTitle.trim() || null
          : null;
      return { url, title };
    }
  } catch {
    // Content script missing until the YouTube tab is refreshed.
  }
  return { url: null, title: null };
}

function resolveYouTubePageUrl(
  info: chrome.contextMenus.OnClickData,
  tabUrl?: string,
  fromContent?: string | null,
): string | null {
  // linkUrl is the card under the cursor (home/feed previews). Page URL is only
  // a watch/Shorts page when the user is already on that video.
  const candidates = [fromContent, info.linkUrl, tabUrl, info.pageUrl, info.frameUrl];
  for (const candidate of candidates) {
    const normalized = normalizeCandidate(candidate ?? undefined);
    if (normalized) {
      return normalized;
    }
  }
  return null;
}

async function saveYouTubeVideoFromContext(
  info: chrome.contextMenus.OnClickData,
  tabId: number | undefined,
  tabUrl?: string,
  tabTitle?: string,
): Promise<string> {
  const fromContent = tabId === undefined ? { url: null, title: null } : await requestLastYouTubeTarget(tabId);
  const sourceUrl = resolveYouTubePageUrl(info, tabUrl, fromContent.url);
  if (!sourceUrl) {
    throw new Error(
      "Could not read this YouTube URL. Open the watch or Shorts page, reload the tab, then try again.",
    );
  }
  const details = await fetchYouTubeDetails(sourceUrl);
  const title = details.title || fromContent.title || youtubeTitleFromTab(tabTitle) || "YouTube video";
  return saveLinkUrl(sourceUrl, title, details.thumbnailUrl ?? undefined);
}

function thumbnailFromYouTubeUrl(sourceUrl: string): string | null {
  try {
    const url = new URL(sourceUrl);
    const shorts = url.pathname.match(/\/shorts\/([A-Za-z0-9_-]+)/);
    const videoId = url.searchParams.get("v") || shorts?.[1];
    if (!videoId) {
      return null;
    }
    return `https://i.ytimg.com/vi/${encodeURIComponent(videoId)}/hqdefault.jpg`;
  } catch {
    return null;
  }
}

async function fetchYouTubeDetails(
  sourceUrl: string,
): Promise<{ title: string | null; thumbnailUrl: string | null }> {
  const fallbackThumb = thumbnailFromYouTubeUrl(sourceUrl);
  const endpoint = `https://www.youtube.com/oembed?format=json&url=${encodeURIComponent(sourceUrl)}`;
  let lastError: Error | null = null;
  for (let attempt = 1; attempt <= 2; attempt += 1) {
    try {
      const response = await fetch(endpoint);
      if (!response.ok) {
        throw new Error(
          `YouTube oEmbed failed with status ${response.status} for ${sourceUrl}: ${await response.text()}`,
        );
      }
      const body = (await response.json()) as { title?: unknown; thumbnail_url?: unknown };
      const title = typeof body.title === "string" ? body.title.trim() : "";
      const thumbnailUrl =
        typeof body.thumbnail_url === "string" && body.thumbnail_url.startsWith("https://")
          ? body.thumbnail_url
          : fallbackThumb;
      return { title: title || null, thumbnailUrl };
    } catch (error) {
      lastError = error instanceof Error ? error : new Error(String(error));
      console.warn(
        JSON.stringify({
          event: "youtube_oembed_failed",
          attempt,
          sourceUrl,
          message: lastError.message,
        }),
      );
    }
  }
  if (lastError) {
    console.warn(
      JSON.stringify({
        event: "youtube_oembed_gave_up",
        sourceUrl,
        message: lastError.message,
      }),
    );
  }
  return { title: null, thumbnailUrl: fallbackThumb };
}

async function requestLastContextImage(tabId: number): Promise<string | null> {
  try {
    const response = (await chrome.tabs.sendMessage(tabId, {
      type: "GET_LAST_CONTEXT_IMAGE",
    })) as ExtensionResponse;
    if (response?.ok === true && "imageUrl" in response) {
      return typeof response.imageUrl === "string" ? response.imageUrl : null;
    }
  } catch {
    // Content script may be missing after reload.
  }
  return null;
}

async function resolveImageSrcUrl(
  info: chrome.contextMenus.OnClickData,
  tabId: number,
): Promise<string> {
  if (typeof info.srcUrl === "string" && info.srcUrl.startsWith("http")) {
    return info.srcUrl;
  }
  const fromContent = await requestLastContextImage(tabId);
  if (fromContent) {
    return fromContent;
  }
  throw new Error("No image found at the click target.");
}

async function savePage(): Promise<string> {
  const tabId = await getActiveTabId();
  return savePageFromTab(tabId);
}

async function saveSelection(): Promise<string> {
  const tabId = await getActiveTabId();
  const page = await requestPageCapture(tabId);
  return saveSelectionText(tabId, page.selectedText, page.sourceUrl);
}

async function syncImageMenuContexts(tabUrl?: string): Promise<void> {
  // On X, photos are often covered by a link overlay, so Chrome reports "link"
  // instead of "image". Enable both there only to avoid a Contexo submenu elsewhere.
  const contexts: chrome.contextMenus.ContextType[] = isXTabUrl(tabUrl)
    ? ["image", "link"]
    : ["image"];
  try {
    await chrome.contextMenus.update(CONTEXT_MENU_SAVE_IMAGE, { contexts });
  } catch {
    // Menu may not exist yet during first install race.
  }
}

function registerContextMenus(): void {
  chrome.contextMenus.removeAll(() => {
    // Keep contexts mutually exclusive so Chrome does not collapse multiple
    // Contexo items into a "Contexo" submenu (e.g. linked images match both
    // "link" and "image"). Use "page" only for save-page — not "link".
    chrome.contextMenus.create({
      id: CONTEXT_MENU_SAVE_PAGE,
      title: "Save page to Contexo",
      contexts: ["page"],
    });
    chrome.contextMenus.create({
      id: CONTEXT_MENU_SAVE_SELECTION,
      title: "Add to Contexo",
      contexts: ["selection"],
    });
    chrome.contextMenus.create(
      {
        id: CONTEXT_MENU_SAVE_IMAGE,
        title: "Add image to Contexo",
        contexts: ["image"],
      },
      () => {
        void chrome.tabs.query({ active: true, currentWindow: true }).then((tabs) => {
          void syncImageMenuContexts(tabs[0]?.url);
        });
      },
    );
    // Same Chrome video menu as Fabric/other clippers (native browser menu on <video>).
    chrome.contextMenus.create({
      id: CONTEXT_MENU_SAVE_YOUTUBE_VIDEO,
      title: "Add to Contexo",
      contexts: ["video"],
      documentUrlPatterns: [...YOUTUBE_DOCUMENT_URL_PATTERNS],
    });
  });
}

chrome.runtime.onInstalled.addListener(() => {
  registerContextMenus();
});

chrome.runtime.onStartup.addListener(() => {
  registerContextMenus();
});

// MV3 service workers can wake without onStartup; keep menus registered.
registerContextMenus();

chrome.tabs.onActivated.addListener((activeInfo) => {
  void chrome.tabs.get(activeInfo.tabId).then((tab) => {
    void syncImageMenuContexts(tab.url);
  });
});

chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (changeInfo.url || changeInfo.status === "complete") {
    void chrome.tabs.query({ active: true, currentWindow: true }).then((tabs) => {
      if (tabs[0]?.id === tabId) {
        void syncImageMenuContexts(tab.url);
      }
    });
  }
});

chrome.contextMenus.onClicked.addListener((info, tab) => {
  const tabId = tab?.id;
  const tabUrl = tab?.url;
  if (tabId === undefined) {
    void flashBadge("!");
    return;
  }

  void (async () => {
    try {
      if (info.menuItemId === CONTEXT_MENU_SAVE_PAGE) {
        const linkUrl =
          typeof info.linkUrl === "string" && info.linkUrl.startsWith("http")
            ? info.linkUrl
            : undefined;
        await savePageFromTab(tabId, linkUrl);
        await flashBadge("✓");
        return;
      }
      if (info.menuItemId === CONTEXT_MENU_SAVE_SELECTION) {
        const selection =
          typeof info.selectionText === "string" ? info.selectionText : "";
        await saveSelectionText(tabId, selection, tabUrl?.startsWith("http") ? tabUrl : undefined);
        await flashBadge("✓");
        return;
      }
      if (info.menuItemId === CONTEXT_MENU_SAVE_IMAGE) {
        const srcUrl = await resolveImageSrcUrl(info, tabId);
        await saveImageFromSrcUrl(srcUrl, tabId);
        await flashBadge("✓");
        return;
      }
      if (info.menuItemId === CONTEXT_MENU_SAVE_YOUTUBE_VIDEO) {
        const message = await saveYouTubeVideoFromContext(info, tabId, tabUrl, tab?.title);
        await flashBadge("✓");
        if (message.toLowerCase().includes("already")) {
          await chrome.action.setTitle({ title: `Contexo: ${message}` });
          setTimeout(() => {
            void chrome.action.setTitle({ title: "Save to Contexo" });
          }, 4000);
        }
      }
    } catch (error) {
      await flashBadge("!");
      const message = error instanceof Error ? error.message : "Save failed";
      await chrome.action.setTitle({ title: `Contexo: ${message}` });
      setTimeout(() => {
        void chrome.action.setTitle({ title: "Save to Contexo" });
      }, 4000);
    }
  })();
});

chrome.runtime.onMessageExternal.addListener(
  (message: ExtensionAuthMessage, sender, sendResponse: (response: ExtensionResponse) => void) => {
    if (!isAllowedWebOrigin(sender.origin)) {
      sendResponse({ ok: false, error: "Untrusted origin for extension sign-in." });
      return false;
    }
    if (!message || typeof message !== "object" || !("type" in message)) {
      sendResponse({ ok: false, error: "Invalid extension auth message." });
      return false;
    }

    if (message.type === "EXTENSION_AUTH_FAILED") {
      settleRefreshWaiter(false);
      sendResponse({
        ok: false,
        error: typeof message.error === "string" ? message.error : "Silent auth refresh failed.",
      });
      return false;
    }

    if (message.type !== "EXTENSION_AUTH" || typeof message.accessToken !== "string") {
      sendResponse({ ok: false, error: "Invalid extension auth message." });
      return false;
    }

    void storeAccessToken(message.accessToken)
      .then((user) => {
        settleRefreshWaiter(true);
        sendResponse({ ok: true, user });
      })
      .catch((error: unknown) => {
        settleRefreshWaiter(false);
        sendResponse({
          ok: false,
          error: error instanceof Error ? error.message : "Extension auth failed",
        });
      });
    return true;
  },
);

chrome.runtime.onMessage.addListener(
  (
    message: ExtensionRequest,
    _sender: chrome.runtime.MessageSender,
    sendResponse: (response: ExtensionResponse) => void,
  ) => {
    if (message.type === "SIGN_IN") {
      void beginSignIn()
        .then((statusMessage) => {
          sendResponse({ ok: true, message: statusMessage });
        })
        .catch((error: unknown) => {
          sendResponse({
            ok: false,
            error: error instanceof Error ? error.message : "Sign-in failed",
          });
        });
      return true;
    }

    if (message.type === "SIGN_OUT") {
      void signOut()
        .then(() => {
          sendResponse({ ok: true, message: "Signed out." });
        })
        .catch((error: unknown) => {
          sendResponse({
            ok: false,
            error: error instanceof Error ? error.message : "Sign-out failed",
          });
        });
      return true;
    }

    if (message.type === "OPEN_DASHBOARD") {
      void openDashboard()
        .then(() => {
          sendResponse({ ok: true, message: "Opened dashboard." });
        })
        .catch((error: unknown) => {
          sendResponse({
            ok: false,
            error: error instanceof Error ? error.message : "Could not open dashboard",
          });
        });
      return true;
    }

    if (message.type === "GET_AUTH_STATE") {
      void getAuthState()
        .then((user) => {
          sendResponse({ ok: true, user });
        })
        .catch((error: unknown) => {
          sendResponse({
            ok: false,
            error: error instanceof Error ? error.message : "Could not load auth state",
          });
        });
      return true;
    }

    if (message.type === "ENSURE_CAPTURE") {
      void ensureCaptureReady()
        .then((statusMessage) => {
          sendResponse({ ok: true, message: statusMessage });
        })
        .catch((error: unknown) => {
          sendResponse({
            ok: false,
            error: error instanceof Error ? error.message : "Could not prepare page capture",
          });
        });
      return true;
    }

    if (message.type === "SAVE_LINK") {
      void saveLinkUrl(message.sourceUrl, message.title, message.avatarUrl)
        .then(async (successMessage) => {
          await flashBadge("✓");
          sendResponse({ ok: true, message: successMessage });
        })
        .catch(async (error: unknown) => {
          await flashBadge("!");
          const err = error as ApiError;
          sendResponse({
            ok: false,
            error: err instanceof Error ? err.message : "Save failed",
          });
        });
      return true;
    }

    if (message.type === "SAVE_TEXT") {
      void saveTweetText(message.sourceUrl, message.extractedText, message.title)
        .then(async (successMessage) => {
          await flashBadge("✓");
          sendResponse({ ok: true, message: successMessage });
        })
        .catch(async (error: unknown) => {
          await flashBadge("!");
          const err = error as ApiError;
          sendResponse({
            ok: false,
            error: err instanceof Error ? err.message : "Save failed",
          });
        });
      return true;
    }

    if (message.type === "SAVE_IMAGE") {
      const tabId = _sender.tab?.id;
      if (tabId === undefined) {
        sendResponse({ ok: false, error: "No tab available to save this image." });
        return false;
      }
      void saveImageFromSrcUrl(message.sourceUrl, tabId)
        .then(async (successMessage) => {
          await flashBadge("✓");
          sendResponse({ ok: true, message: successMessage });
        })
        .catch(async (error: unknown) => {
          await flashBadge("!");
          const err = error as ApiError;
          sendResponse({
            ok: false,
            error: err instanceof Error ? err.message : "Save failed",
          });
        });
      return true;
    }

    if (message.type !== "SAVE_PAGE" && message.type !== "SAVE_SELECTION") {
      return;
    }

    const run = message.type === "SAVE_PAGE" ? savePage : saveSelection;
    void run()
      .then((successMessage) => {
        sendResponse({ ok: true, message: successMessage });
      })
      .catch((error: unknown) => {
        const err = error as ApiError;
        if (err.code === "conflict") {
          sendResponse({ ok: false, error: err.message });
          return;
        }
        sendResponse({
          ok: false,
          error: error instanceof Error ? error.message : "Save failed",
        });
      });
    return true;
  },
);
