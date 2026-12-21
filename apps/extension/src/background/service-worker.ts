/**
 * Manifest V3 service worker.
 * Extension-first auth (tab handoff), capture messaging, and FastAPI saves.
 */

import { fetchMe } from "../lib/api";
import { getWebAppOrigin } from "../lib/config";
import { saveImageFromSrcUrlItem, saveInstagramPostItem } from "../save/save-image";
import { saveLinkUrlItem } from "../save/save-link";
import { saveSelectionTextItem, saveTweetTextItem } from "../save/save-text";
import {
  AUTH_REQUEST_STORAGE_KEY,
  TOKEN_STORAGE_KEY,
  USER_STORAGE_KEY,
  type ConnectedUser,
  type ExtensionAuthMessage,
  type ExtensionRequest,
  type ExtensionResponse,
  type PageCapturePayload,
} from "../shared/messages";
import {
  INSTAGRAM_DOCUMENT_URL_PATTERNS,
  canonicalInstagramProfileUrl,
  instagramShortcodeFromUrl,
  isInstagramCdnImageUrl,
  isInstagramTabUrl,
  normalizeInstagramMediaUrl,
  normalizeInstagramPostUrl,
  normalizeInstagramReelUrl,
  postUrlAsReelUrl,
} from "../shared/instagram";
import {
  canonicalLinkedInProfileUrl,
  linkedInProfileSlug,
} from "../shared/linkedin";
import { isHttpUrl } from "../shared/page-meta";
import {
  detectYouTubePageKind,
  normalizeYouTubeChannelUrl,
  normalizeYouTubePlaylistUrl,
  normalizeYouTubeWatchUrl,
  YOUTUBE_DOCUMENT_URL_PATTERNS,
} from "../shared/youtube";
import { isPinterestTabUrl, preferPinterestCloseupUrl } from "../shared/pinterest";
import { isXTabUrl, normalizeXProfileUrl, normalizeXStatusUrl } from "../shared/x";

const SILENT_REFRESH_TIMEOUT_MS = 15_000;
const INTERACTIVE_SIGN_IN_TIMEOUT_MS = 30 * 60_000;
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

function isAllowedWebOrigin(origin: string | undefined): boolean {
  if (!origin) {
    return false;
  }
  return getWebAppOrigin() === origin;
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

let authWrite: Promise<unknown> = Promise.resolve();

function updateAuthStorage<T>(write: () => Promise<T>): Promise<T> {
  const pending = authWrite.then(write);
  authWrite = pending.catch(() => undefined);
  return pending;
}

type AuthRequest = { id: string; expiresAt: number; silent?: boolean; signOut?: boolean };

async function readAuthRequest(): Promise<AuthRequest | undefined> {
  const stored = await chrome.storage.local.get(AUTH_REQUEST_STORAGE_KEY);
  return stored[AUTH_REQUEST_STORAGE_KEY] as AuthRequest | undefined;
}

function newAuthRequest(silent: false): Promise<string>;
function newAuthRequest(silent: true): Promise<string | null>;
function newAuthRequest(silent: boolean): Promise<string | null> {
  return updateAuthStorage(async () => {
    if (silent) {
      const current = await readAuthRequest();
      if (current && !current.silent && current.expiresAt > Date.now()) {
        return null;
      }
    }
    const id = crypto.randomUUID();
    await chrome.storage.local.set({ [AUTH_REQUEST_STORAGE_KEY]: {
      id, silent, expiresAt: Date.now() + (silent ? SILENT_REFRESH_TIMEOUT_MS : INTERACTIVE_SIGN_IN_TIMEOUT_MS),
    } });
    return id;
  });
}

async function readCurrentAuthRequest(id: string): Promise<AuthRequest | undefined> {
  const request = await readAuthRequest();
  if (request?.id === id && typeof request.expiresAt === "number" && request.expiresAt > Date.now()) {
    return request;
  }
}

async function storeAccessToken(token: string, requestId: string): Promise<ConnectedUser> {
  if (!isJwtAccessToken(token)) {
    throw new Error("Sign-in did not return a JWT access token.");
  }
  const me = await fetchMe(token);
  return updateAuthStorage(async () => {
    const request = await readCurrentAuthRequest(requestId);
    if (!request || request.signOut) {
      throw new Error("This sign-in request has expired. Open the extension and try again.");
    }
    if (request.silent) {
      const { user } = await readStoredAuth();
      if (user?.user_id !== me.user_id) {
        throw new Error("The dashboard is signed into a different Contexo account. Reconnect in the extension popup.");
      }
    }
    await chrome.storage.local.set({ [TOKEN_STORAGE_KEY]: token, [USER_STORAGE_KEY]: me });
    await chrome.storage.local.remove(AUTH_REQUEST_STORAGE_KEY);
    return me;
  });
}

function connectDashboardAccount(accessToken: string): Promise<ConnectedUser> {
  return updateAuthStorage(async () => {
    if (!isJwtAccessToken(accessToken)) throw new Error("Dashboard sign-in did not return an access token.");
    const pending = await readAuthRequest();
    if (pending && !pending.silent && pending.expiresAt > Date.now()) {
      throw new Error("Finish the current extension sign-in or sign-out first.");
    }
    const user = await fetchMe(accessToken, AbortSignal.timeout(5_000));
    await chrome.storage.local.set({ [TOKEN_STORAGE_KEY]: accessToken, [USER_STORAGE_KEY]: user });
    await chrome.storage.local.remove(AUTH_REQUEST_STORAGE_KEY);
    settleRefreshWaiter(false);
    return user;
  });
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
    const requestId = await newAuthRequest(true);
    if (!requestId) return false;
    const authUrl = new URL("/auth/extension", getWebAppOrigin());
    authUrl.searchParams.set("extension_id", chrome.runtime.id);
    authUrl.searchParams.set("silent", "1");
    authUrl.searchParams.set("request_id", requestId);
    const result = new Promise<boolean>((resolve) => {
      const timeoutId = setTimeout(() => {
        settleRefreshWaiter(false);
      }, SILENT_REFRESH_TIMEOUT_MS);
      refreshWaiter = { resolve, timeoutId };
    });

    let tabId: number | undefined;
    try {
      tabId = (await chrome.tabs.create({ url: authUrl.toString(), active: false })).id;
    } catch {
      settleRefreshWaiter(false);
    }
    const ok = await result;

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
  settleRefreshWaiter(false);
  const requestId = await newAuthRequest(false);
  const authUrl = new URL("/auth/extension", getWebAppOrigin());
  authUrl.searchParams.set("extension_id", chrome.runtime.id);
  authUrl.searchParams.set("request_id", requestId);
  await chrome.tabs.create({ url: authUrl.toString(), active: true });
  return "Finish signing in in the browser tab, then reopen this popup.";
}

async function signOut(): Promise<void> {
  settleRefreshWaiter(false);
  await updateAuthStorage(() => chrome.storage.local.remove([TOKEN_STORAGE_KEY, USER_STORAGE_KEY, AUTH_REQUEST_STORAGE_KEY]));
}

async function beginSignOut(): Promise<void> {
  settleRefreshWaiter(false);
  const requestId = crypto.randomUUID();
  await updateAuthStorage(async () => {
    await chrome.storage.local.remove([TOKEN_STORAGE_KEY, USER_STORAGE_KEY, AUTH_REQUEST_STORAGE_KEY]);
    await chrome.storage.local.set({ [AUTH_REQUEST_STORAGE_KEY]: {
      id: requestId, signOut: true, expiresAt: Date.now() + 60_000,
    } });
  });
  const url = new URL("/auth/extension", getWebAppOrigin());
  url.searchParams.set("extension_id", chrome.runtime.id);
  url.searchParams.set("request_id", requestId);
  url.searchParams.set("sign_out", "1");
  await chrome.tabs.create({ url: url.href, active: true });
}

async function openDashboard(): Promise<void> {
  await chrome.tabs.create({
    url: `${getWebAppOrigin()}/categories`,
    active: true,
  });
}

async function getAuthState(): Promise<ConnectedUser | null> {
  const { token, user } = await readStoredAuth();
  return token && isJwtAccessToken(token) ? user : null;
}

async function withFreshAccessToken<T>(run: (token: string) => Promise<T>): Promise<T> {
  const token = await ensureSignedInOrPrompt();
  try {
    return await run(token);
  } catch (error) {
    if (!isUnauthorizedError(error)) {
      throw error;
    }
    const beforeRefresh = await readStoredAuth();
    if (beforeRefresh.token !== token || !beforeRefresh.user) {
      throw new Error("Your Contexo account changed. Try saving again.");
    }
    const refreshed = await refreshAccessToken();
    if (!refreshed) {
      throw new Error(REFRESH_SESSION_ERROR);
    }
    const renewed = await readStoredAuth();
    if (!renewed.token || renewed.user?.user_id !== beforeRefresh.user.user_id) {
      throw new Error("Your Contexo account changed. Try saving again.");
    }
    return run(renewed.token);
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
  const metaContent = (selectors: string[]): string | null => {
    for (const selector of selectors) {
      const el = document.querySelector(selector);
      const content = el?.getAttribute("content")?.trim();
      if (content) {
        return content;
      }
    }
    return null;
  };
  const ogTitle = metaContent(['meta[property="og:title"]', 'meta[name="twitter:title"]']);
  const rawImage = metaContent([
    'meta[property="og:image"]',
    'meta[property="og:image:url"]',
    'meta[name="twitter:image"]',
    'meta[name="twitter:image:src"]',
  ]);
  let previewImageUrl: string | null = null;
  if (rawImage) {
    try {
      const absolute = new URL(rawImage, window.location.href).toString();
      if (absolute.startsWith("http://") || absolute.startsWith("https://")) {
        previewImageUrl = absolute;
      }
    } catch {
      previewImageUrl = null;
    }
  }
  let faviconUrl: string | null = null;
  let bestScore = -1;
  for (const el of Array.from(document.querySelectorAll("link[rel][href]"))) {
    const rel = (el.getAttribute("rel") || "").toLowerCase();
    if (rel.includes("mask-icon")) continue;
    const tokens = rel.split(/\s+/);
    if (
      !tokens.includes("icon") &&
      !tokens.includes("apple-touch-icon") &&
      !tokens.includes("apple-touch-icon-precomposed")
    ) {
      continue;
    }
    const href = el.getAttribute("href")?.trim();
    if (!href) continue;
    let absolute: string;
    try {
      absolute = new URL(href, window.location.href).toString();
    } catch {
      continue;
    }
    if (!absolute.startsWith("http://") && !absolute.startsWith("https://")) continue;
    const sizes = el.getAttribute("sizes") || "";
    const parsed = sizes
      .split(/\s+/)
      .map((part) => Number.parseInt(part, 10))
      .filter((size) => Number.isFinite(size) && size > 0);
    let score = parsed.length > 0 ? Math.max(...parsed) : 0;
    if (rel.includes("apple-touch-icon")) score += 180;
    const type = (el.getAttribute("type") || "").toLowerCase();
    if (type.includes("svg") || absolute.toLowerCase().endsWith(".svg")) score += 1000;
    if (score > bestScore) {
      bestScore = score;
      faviconUrl = absolute;
    }
  }
  const rawPageText = document.body?.innerText ?? "";
  const pageText = rawPageText.replace(/\s+/g, " ").trim();
  return {
    title: document.title || window.location.href,
    sourceUrl: window.location.href,
    selectedText: liveSelection || w.__contexoLastSelection || "",
    enrichedTitle: ogTitle,
    previewImageUrl,
    faviconUrl,
    pageText: pageText.length >= 20 ? pageText.slice(0, 8000) : null,
    enricher: "og:scripting-fallback",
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
const CONTEXT_MENU_SAVE_INSTAGRAM = "contexo-save-instagram";
const CONTEXT_MENU_SAVE_INSTAGRAM_IMAGE = "contexo-save-instagram-image";


async function flashBadge(text: string, clearAfterMs = 2500): Promise<void> {
  await chrome.action.setBadgeText({ text });
  await chrome.action.setBadgeBackgroundColor({ color: text === "!" ? "#B91C1C" : "#4B5563" });
  setTimeout(() => {
    void chrome.action.setBadgeText({ text: "" });
  }, clearAfterMs);
}

async function ensureSignedInOrPrompt(): Promise<string> {
  const { token, user } = await readStoredAuth();
  if (token && user && isJwtAccessToken(token)) return token;
  await beginSignIn();
  throw new Error("Sign in to Contexo before saving.");
}

function bestPageTitle(page: PageCapturePayload, fallback?: string): string {
  const enriched = page.enrichedTitle?.trim();
  if (enriched) {
    return enriched;
  }
  const title = page.title?.trim();
  if (title) {
    return title;
  }
  return fallback || page.sourceUrl;
}

function logEnrichment(fields: Record<string, unknown>): void {
  console.info(JSON.stringify({ event: "page_enrichment", ...fields }));
}

async function savePageFromTab(tabId: number, sourceUrlOverride?: string): Promise<string> {
  const page = await requestPageCapture(tabId);
  // Prefer the open page URL for host-specific enrichment; linkUrl override is
  // only used when the capture did not rewrite sourceUrl (e.g. X/YouTube canonical).
  const capturedUrl = page.sourceUrl;
  const sourceUrl = sourceUrlOverride && !page.enricher?.startsWith("x:") && !page.enricher?.startsWith("youtube:")
    ? sourceUrlOverride
    : capturedUrl;

  const youtubeWatchUrl = normalizeYouTubeWatchUrl(sourceUrlOverride || sourceUrl);
  if (youtubeWatchUrl) {
    const details = await fetchYouTubeDetails(youtubeWatchUrl);
    const title =
      details.title ||
      page.enrichedTitle ||
      youtubeTitleFromTab(page.title) ||
      "YouTube video";
    logEnrichment({
      enricher: "youtube:watch",
      sourceUrl: youtubeWatchUrl,
      hasPreview: Boolean(details.thumbnailUrl),
    });
    return saveLinkUrl(youtubeWatchUrl, title, details.thumbnailUrl ?? undefined);
  }

  const youtubePlaylistUrl = normalizeYouTubePlaylistUrl(sourceUrl);
  const youtubeChannelUrl = normalizeYouTubeChannelUrl(sourceUrl);
  if (youtubePlaylistUrl || youtubeChannelUrl) {
    const canonical = youtubePlaylistUrl || youtubeChannelUrl!;
    const kind = detectYouTubePageKind(canonical);
    let title = page.enrichedTitle || youtubeTitleFromTab(page.title);
    let thumbnail = page.previewImageUrl && isHttpUrl(page.previewImageUrl) ? page.previewImageUrl : null;
    try {
      const details = await fetchYouTubeDetails(canonical);
      title = details.title || title;
      thumbnail = details.thumbnailUrl || thumbnail;
    } catch {
      // Soft-fail: page meta / DOM preview is enough.
    }
    logEnrichment({
      enricher: `youtube:${kind}`,
      sourceUrl: canonical,
      hasPreview: Boolean(thumbnail),
    });
    return saveLinkUrl(canonical, title || (kind === "playlist" ? "YouTube playlist" : "YouTube channel"), thumbnail ?? undefined);
  }

  const xStatusUrl = normalizeXStatusUrl(sourceUrl);
  if (xStatusUrl) {
    const text = page.pageText?.trim() || page.enrichedTitle?.trim() || page.title?.trim();
    if (text) {
      logEnrichment({ enricher: "x:status", sourceUrl: xStatusUrl, hasPreview: false });
      return saveTweetText(xStatusUrl, text, page.enrichedTitle || undefined);
    }
    // Fall through to link save if tweet body was empty.
  }

  const xProfileUrl = normalizeXProfileUrl(sourceUrl);
  if (xProfileUrl) {
    const handle = xProfileUrl.replace("https://x.com/", "");
    const avatar =
      page.previewImageUrl &&
      isHttpUrl(page.previewImageUrl) &&
      page.previewImageUrl.includes("/profile_images/")
        ? page.previewImageUrl
        : undefined;
    logEnrichment({ enricher: "x:profile", sourceUrl: xProfileUrl, hasPreview: Boolean(avatar) });
    return saveLinkUrl(xProfileUrl, `@${handle}`, avatar);
  }

  // Reels before /p/ posts — a video tile may surface as /p/{code} with kind=reel.
  const fromTile = await requestLastInstagramTarget(tabId);
  const reelFromPage = normalizeInstagramReelUrl(sourceUrl);
  const reelFromTile =
    fromTile.kind === "reel"
      ? normalizeInstagramReelUrl(fromTile.mediaUrl || "") ||
        (fromTile.mediaUrl ? postUrlAsReelUrl(fromTile.mediaUrl) : null)
      : null;
  const instagramReelUrl = reelFromPage || reelFromTile;
  if (instagramReelUrl) {
    const pageCode = instagramShortcodeFromUrl(instagramReelUrl);
    const tileCode = fromTile.mediaUrl ? instagramShortcodeFromUrl(fromTile.mediaUrl) : null;
    const tileMatchesPage = Boolean(pageCode && tileCode && pageCode === tileCode);
    const tileCover =
      tileMatchesPage && fromTile.imageUrl && isInstagramCdnImageUrl(fromTile.imageUrl)
        ? fromTile.imageUrl
        : null;
    const pageCover =
      page.previewImageUrl && isInstagramCdnImageUrl(page.previewImageUrl)
        ? page.previewImageUrl
        : null;
    logEnrichment({
      enricher: "instagram:reel",
      sourceUrl: instagramReelUrl,
      hasPreview: Boolean(tileCover || pageCover),
    });
    return saveLinkUrl(instagramReelUrl, "Reel", tileCover || pageCover || undefined);
  }

  const instagramPostUrl = normalizeInstagramPostUrl(sourceUrl);
  if (instagramPostUrl) {
    const imageUrl =
      (fromTile.imageUrl && isHttpUrl(fromTile.imageUrl) ? fromTile.imageUrl : null) ||
      (page.previewImageUrl && isHttpUrl(page.previewImageUrl) ? page.previewImageUrl : null);
    logEnrichment({
      enricher: "instagram:post",
      sourceUrl: instagramPostUrl,
      hasPreview: Boolean(imageUrl),
    });
    return saveInstagramPost(
      instagramPostUrl,
      imageUrl,
      fromTile.title || page.enrichedTitle || "Post",
    );
  }

  const instagramProfileUrl = canonicalInstagramProfileUrl(sourceUrl);
  if (instagramProfileUrl) {
    const urlHandle = instagramProfileUrl.split("/").filter(Boolean).pop() || "";
    const seenHandle = page.enrichedTitle?.match(/^@([A-Za-z0-9._]{1,30})$/)?.[1];
    const handle = seenHandle || urlHandle;
    const avatar =
      page.previewImageUrl && isInstagramCdnImageUrl(page.previewImageUrl)
        ? page.previewImageUrl
        : undefined;
    logEnrichment({
      enricher: "instagram:profile",
      sourceUrl: instagramProfileUrl,
      hasPreview: Boolean(avatar),
    });
    return saveLinkUrl(instagramProfileUrl, `@${handle}`, avatar);
  }

  const linkedInProfileUrl = canonicalLinkedInProfileUrl(sourceUrl);
  if (linkedInProfileUrl) {
    const slug = linkedInProfileSlug(linkedInProfileUrl) || "";
    const avatar =
      page.previewImageUrl && isHttpUrl(page.previewImageUrl) ? page.previewImageUrl : undefined;
    logEnrichment({
      enricher: "linkedin:profile",
      sourceUrl: linkedInProfileUrl,
      hasPreview: Boolean(avatar),
    });
    return saveLinkUrl(
      linkedInProfileUrl,
      page.enrichedTitle || (slug ? slug.replace(/-/g, " ") : "LinkedIn profile"),
      avatar,
    );
  }

  const title = bestPageTitle(page);
  const preview =
    page.previewImageUrl && isHttpUrl(page.previewImageUrl)
      ? page.previewImageUrl
      : page.faviconUrl && isHttpUrl(page.faviconUrl)
        ? page.faviconUrl
        : undefined;
  logEnrichment({
    enricher: page.enricher || "generic",
    sourceUrl,
    hasPreview: Boolean(preview),
  });
  return saveLinkUrl(sourceUrl, title, preview, page.pageText ?? undefined);
}

async function saveSelectionText(
  tabId: number,
  selectedText: string,
  sourceUrl?: string,
): Promise<string> {
  let pageSourceUrl = sourceUrl;
  try {
    const page = await requestPageCapture(tabId);
    pageSourceUrl = pageSourceUrl || page.sourceUrl;
  } catch {
    // Context-menu selectionText is enough; page capture is best-effort for URL.
  }
  return saveSelectionTextItem(withFreshAccessToken, {
    selectedText,
    sourceUrl: pageSourceUrl,
  });
}

async function saveImageFromSrcUrl(srcUrl: string, tabId: number): Promise<string> {
  let pageTitle: string | undefined;
  try {
    const page = await requestPageCapture(tabId);
    pageTitle = page.title;
  } catch {
    // Title is best-effort; srcUrl is enough to save.
  }
  return saveImageFromSrcUrlItem(withFreshAccessToken, srcUrl, pageTitle);
}

async function saveTweetText(sourceUrl: string, extractedText: string, title?: string): Promise<string> {
  return saveTweetTextItem(withFreshAccessToken, sourceUrl, extractedText, title);
}

async function saveLinkUrl(
  sourceUrl: string,
  title?: string,
  avatarUrl?: string,
  indexedText?: string,
): Promise<string> {
  return saveLinkUrlItem(withFreshAccessToken, sourceUrl, title, avatarUrl, indexedText);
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

async function saveInstagramPost(
  postUrl: string,
  imageUrl: string | null,
  title: string,
): Promise<string> {
  return saveInstagramPostItem(withFreshAccessToken, postUrl, imageUrl, title);
}

async function requestLastInstagramTarget(
  tabId: number,
): Promise<{
  mediaUrl: string | null;
  imageUrl: string | null;
  kind: "reel" | "post" | "profile" | null;
  title: string | null;
}> {
  try {
    const response = (await chrome.tabs.sendMessage(tabId, {
      type: "GET_LAST_INSTAGRAM_TARGET",
    })) as ExtensionResponse;
    if (response?.ok === true && "instagramMediaUrl" in response) {
      return {
        mediaUrl:
          typeof response.instagramMediaUrl === "string" ? response.instagramMediaUrl : null,
        imageUrl:
          typeof response.instagramImageUrl === "string" ? response.instagramImageUrl : null,
        kind:
          response.instagramKind === "reel" ||
          response.instagramKind === "post" ||
          response.instagramKind === "profile"
            ? response.instagramKind
            : null,
        title:
          "instagramTitle" in response && typeof response.instagramTitle === "string"
            ? response.instagramTitle
            : null,
      };
    }
  } catch {
    // Content script may be missing until the Instagram tab is refreshed.
  }
  return { mediaUrl: null, imageUrl: null, kind: null, title: null };
}

async function saveInstagramFromContext(
  info: chrome.contextMenus.OnClickData,
  tabId: number,
): Promise<string> {
  const fromContent = await requestLastInstagramTarget(tabId);
  const linkCandidate =
    typeof info.linkUrl === "string" && info.linkUrl.startsWith("http") ? info.linkUrl : null;
  // Include reel page URL so an open reel never falls through to CDN-only Images.
  const rawMediaUrl =
    normalizeInstagramMediaUrl(linkCandidate || "") ||
    fromContent.mediaUrl ||
    normalizeInstagramReelUrl(info.pageUrl || "") ||
    normalizeInstagramPostUrl(info.pageUrl || "") ||
    null;

  // Cover/photo from the clicked tile / image only — not page og:image.
  const tileImage =
    (typeof info.srcUrl === "string" && isHttpUrl(info.srcUrl) ? info.srcUrl : null) ||
    (fromContent.imageUrl && isHttpUrl(fromContent.imageUrl) ? fromContent.imageUrl : null);

  const reelShaped =
    fromContent.kind === "reel" ||
    Boolean(rawMediaUrl && normalizeInstagramReelUrl(rawMediaUrl)) ||
    Boolean(normalizeInstagramReelUrl(info.pageUrl || ""));

  // Video tiles sometimes use /p/{code}; force canonical reel URL and Links save.
  let reelUrl: string | null = null;
  if (reelShaped) {
    reelUrl =
      (rawMediaUrl && normalizeInstagramReelUrl(rawMediaUrl)) ||
      (rawMediaUrl ? postUrlAsReelUrl(rawMediaUrl) : null) ||
      normalizeInstagramReelUrl(info.pageUrl || "") ||
      (fromContent.mediaUrl ? postUrlAsReelUrl(fromContent.mediaUrl) : null);
  }

  if (reelUrl) {
    let cover = tileImage && isInstagramCdnImageUrl(tileImage) ? tileImage : undefined;
    const openReel = normalizeInstagramReelUrl(info.pageUrl || "");
    if (!cover && openReel && openReel === normalizeInstagramReelUrl(reelUrl)) {
      const page = await requestPageCapture(tabId);
      if (page.previewImageUrl && isInstagramCdnImageUrl(page.previewImageUrl)) {
        cover = page.previewImageUrl;
      }
    }
    logEnrichment({
      enricher: "instagram:reel",
      sourceUrl: reelUrl,
      hasPreview: Boolean(cover),
    });
    return saveLinkUrl(reelUrl, "Reel", cover);
  }

  if (reelShaped) {
    throw new Error(
      "Could not resolve this Instagram reel URL. Reload the tab and right-click the reel again.",
    );
  }

  const mediaUrl = rawMediaUrl;
  const isPost = Boolean(mediaUrl && normalizeInstagramPostUrl(mediaUrl));

  // Photo posts always go to Images, even when the CDN file URL is missing.
  // Click opens the post; the picture is stored when we could read it.
  if (isPost && mediaUrl) {
    logEnrichment({
      enricher: "instagram:post",
      sourceUrl: mediaUrl,
      hasPreview: Boolean(tileImage),
    });
    return saveInstagramPost(mediaUrl, tileImage, fromContent.title || "Post");
  }

  // Avatar clicks only. A grid tile on a profile page must not become the profile photo.
  const clickedProfile =
    fromContent.kind === "profile"
      ? canonicalInstagramProfileUrl(fromContent.mediaUrl || info.pageUrl || "")
      : null;
  const profileUrl =
    clickedProfile ||
    (!tileImage ? canonicalInstagramProfileUrl(linkCandidate || info.pageUrl || "") : null);
  if (profileUrl && (fromContent.kind === "profile" || !rawMediaUrl)) {
    const urlHandle = profileUrl.split("/").filter(Boolean).pop() || "";
    let handle = fromContent.title?.match(/^@([A-Za-z0-9._]{1,30})$/)?.[1] || urlHandle;
    let avatar: string | undefined;
    if (fromContent.kind === "profile" && tileImage && isInstagramCdnImageUrl(tileImage)) {
      avatar = tileImage;
    } else if (!tileImage) {
      const page = await requestPageCapture(tabId);
      const pageHandle = page.enrichedTitle?.match(/^@([A-Za-z0-9._]{1,30})$/)?.[1];
      if (pageHandle) {
        handle = pageHandle;
      }
      if (page.previewImageUrl && isInstagramCdnImageUrl(page.previewImageUrl)) {
        avatar = page.previewImageUrl;
      }
    }
    logEnrichment({
      enricher: "instagram:profile",
      sourceUrl: profileUrl,
      hasPreview: Boolean(avatar),
    });
    return saveLinkUrl(profileUrl, `@${handle}`, avatar);
  }

  // A bare CDN file on Instagram is a tile we failed to identify — do not file it under Images.
  if (tileImage && isInstagramCdnImageUrl(tileImage)) {
    throw new Error(
      "Could not tell which Instagram reel or photo was clicked. Reload the tab and right-click the tile again.",
    );
  }

  throw new Error(
    "Could not tell which Instagram photo or reel was clicked. Reload the tab and right-click the tile again.",
  );
}

async function resolveImageSrcUrl(
  info: chrome.contextMenus.OnClickData,
  tabId: number,
): Promise<string> {
  if (typeof info.srcUrl === "string" && info.srcUrl.startsWith("http")) {
    return preferPinterestCloseupUrl(info.srcUrl);
  }
  const fromContent = await requestLastContextImage(tabId);
  if (fromContent) {
    return preferPinterestCloseupUrl(fromContent);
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
  // On X and Pinterest, photos are often covered by a link overlay, so Chrome
  // reports "link" instead of "image". Enable both there only to avoid a Contexo
  // submenu elsewhere. Instagram uses contexo-save-instagram for link/image/video —
  // hide the generic image item there so two Contexo rows do not appear.
  try {
    if (isInstagramTabUrl(tabUrl)) {
      await chrome.contextMenus.update(CONTEXT_MENU_SAVE_IMAGE, {
        contexts: ["editable"],
        enabled: false,
      });
      return;
    }
    const contexts: chrome.contextMenus.ContextType[] =
      isXTabUrl(tabUrl) || isPinterestTabUrl(tabUrl) ? ["image", "link"] : ["image"];
    await chrome.contextMenus.update(CONTEXT_MENU_SAVE_IMAGE, {
      contexts,
      enabled: true,
    });
  } catch {
    // Menu may not exist yet during first install race.
  }
}

function registerContextMenus(): void {
  chrome.contextMenus.removeAll(() => {
    // Keep contexts mutually exclusive so Chrome does not collapse multiple
    // Contexo items into a "Contexo" submenu (e.g. linked images match both
    // "link" and "image"). Use "page" only for save-page — not "link".
    // Instagram grid tiles are links; they use contexo-save-instagram instead.
    chrome.contextMenus.create({
      id: CONTEXT_MENU_SAVE_PAGE,
      title: "Add to Contexo",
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
    // Instagram profile grid wraps reels/photos in <a>; page context never fires.
    // Photo posts toggle the image-titled item on so the menu says "Add image to Contexo".
    chrome.contextMenus.create({
      id: CONTEXT_MENU_SAVE_INSTAGRAM_IMAGE,
      title: "Add image to Contexo",
      contexts: ["link", "image", "video"],
      documentUrlPatterns: [...INSTAGRAM_DOCUMENT_URL_PATTERNS],
      enabled: false,
    });
    chrome.contextMenus.create({
      id: CONTEXT_MENU_SAVE_INSTAGRAM,
      title: "Add to Contexo",
      contexts: ["link", "image", "video"],
      documentUrlPatterns: [...INSTAGRAM_DOCUMENT_URL_PATTERNS],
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
        // Instagram uses CONTEXT_MENU_SAVE_INSTAGRAM for link overlays; skip double-save.
        if (isInstagramTabUrl(tabUrl)) {
          await saveInstagramFromContext(info, tabId);
          await flashBadge("✓");
          return;
        }
        const srcUrl = await resolveImageSrcUrl(info, tabId);
        await saveImageFromSrcUrl(srcUrl, tabId);
        await flashBadge("✓");
        return;
      }
      if (
        info.menuItemId === CONTEXT_MENU_SAVE_INSTAGRAM ||
        info.menuItemId === CONTEXT_MENU_SAVE_INSTAGRAM_IMAGE
      ) {
        await saveInstagramFromContext(info, tabId);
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
    if (message.type === "EXTENSION_DASHBOARD_AUTH") {
      if (sender.frameId !== 0 || sender.url?.split("?")[0] !== `${getWebAppOrigin()}/auth/dashboard-signed-in` ||
          typeof message.accessToken !== "string") {
        sendResponse({ ok: false, error: "Invalid dashboard sign-in message." });
        return false;
      }
      void connectDashboardAccount(message.accessToken).then(
        (user) => sendResponse({ ok: true, user }),
        (error: unknown) => sendResponse({ ok: false, error: error instanceof Error ? error.message : "Dashboard sign-in failed." }),
      );
      return true;
    }

    if (typeof message.requestId !== "string" || (message.type !== "EXTENSION_AUTH" && message.type !== "EXTENSION_AUTH_FAILED" && message.type !== "EXTENSION_CONFIRM_SIGN_OUT")) {
      sendResponse({ ok: false, error: "Invalid extension auth message." });
      return false;
    }
    if (message.type === "EXTENSION_CONFIRM_SIGN_OUT") {
      void updateAuthStorage(async () => {
        const request = await readCurrentAuthRequest(message.requestId);
        if (!request?.signOut) throw new Error("This extension sign-out request has expired.");
        await chrome.storage.local.remove(AUTH_REQUEST_STORAGE_KEY);
      }).then(() => sendResponse({ ok: true, message: "Sign-out confirmed." }), () => {
        sendResponse({ ok: false, error: "This extension sign-out request has expired." });
      });
      return true;
    }
    void (async () => {
      if (!await readCurrentAuthRequest(message.requestId)) {
        throw new Error("This extension sign-in request has expired.");
      }
      if (message.type === "EXTENSION_AUTH_FAILED") {
        throw new Error(message.error || "Extension sign-in failed.");
      }
      return storeAccessToken(message.accessToken,message.requestId);
    })()
      .then((user) => {
        settleRefreshWaiter(true);
        sendResponse({ ok: true, user });
      })
      .catch(async (error: unknown) => {
        if (await readCurrentAuthRequest(message.requestId)) settleRefreshWaiter(false);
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
    sender: chrome.runtime.MessageSender,
    sendResponse: (response: ExtensionResponse) => void,
  ) => {
    if (message.type === "SET_INSTAGRAM_MENU") {
      const showImage = message.mode === "image";
      chrome.contextMenus.update(
        CONTEXT_MENU_SAVE_INSTAGRAM_IMAGE,
        { enabled: showImage },
        () => {
          chrome.contextMenus.update(CONTEXT_MENU_SAVE_INSTAGRAM, { enabled: !showImage }, () => {
            sendResponse({
              ok: true,
              message: showImage ? "Add image to Contexo" : "Add to Contexo",
            });
          });
        },
      );
      return true;
    }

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

    if (message.type === "DASHBOARD_SIGNED_OUT") {
      if (!isAllowedWebOrigin(sender.origin)) return false;
      void signOut().then(() => sendResponse({ ok: true, message: "Signed out." }), () => {
        sendResponse({ ok: false, error: "Extension sign-out failed." });
      });
      return true;
    }

    if (message.type === "SIGN_OUT") {
      void beginSignOut()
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
      const tabId = sender.tab?.id;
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
