import type { ExtensionRequest, ExtensionResponse, PageCapturePayload } from "../shared/messages";
import { getWebAppOrigin } from "../lib/config";
import {
  canonicalInstagramProfileUrl,
  detectInstagramPageKind,
  instagramMediaLabel,
  isInstagramHost,
  normalizeInstagramMediaUrl,
  normalizeInstagramPostUrl,
  normalizeInstagramReelUrl,
  postUrlAsReelUrl,
} from "../shared/instagram";
import {
  detectLinkedInPageKind,
  isLinkedInCdnImageUrl,
  isLinkedInHost,
  linkedInProfileSlug,
} from "../shared/linkedin";
import { isHttpUrl, readOpenGraphPreview, readPageTextExcerpt, readSiteIcon } from "../shared/page-meta";
import {
  detectYouTubePageKind,
  isYouTubeHost,
  normalizeYouTubeChannelUrl,
  normalizeYouTubePlaylistUrl,
  normalizeYouTubeWatchUrl,
} from "../shared/youtube";
import {
  isPinterestCdnImageUrl,
  isPinterestHost,
  preferPinterestCloseupUrl,
} from "../shared/pinterest";
import { isXHost, normalizeXProfileUrl, normalizeXStatusUrl } from "../shared/x";
import { installXMenuCapture } from "./x-menus";

/**
 * CRXJS IIFE content script (no Vite HMR client on host pages).
 * Avoids chrome-extension://invalid/ floods when an unpacked extension reloads.
 */
function isExtensionContextValid(): boolean {
  try {
    return Boolean(chrome.runtime?.id);
  } catch {
    return false;
  }
}

function firstHttpImage(selectors: string[]): string | null {
  for (const selector of selectors) {
    const el = document.querySelector(selector);
    if (el instanceof HTMLImageElement) {
      const src = el.currentSrc || el.src;
      if (isHttpUrl(src)) {
        return src;
      }
    }
  }
  return null;
}

function textFromSelectors(selectors: string[]): string | null {
  for (const selector of selectors) {
    const el = document.querySelector(selector);
    const text = el?.textContent?.replace(/\s+/g, " ").trim();
    if (text) {
      return text;
    }
  }
  return null;
}

function enrichLinkedIn(og: { title: string | null; previewImageUrl: string | null }): {
  title: string | null;
  previewImageUrl: string | null;
  enricher: string;
} {
  const kind = detectLinkedInPageKind(window.location.href);
  let title = og.title;
  let previewImageUrl = og.previewImageUrl;

  if (kind === "profile") {
    const slug = linkedInProfileSlug(window.location.href);
    title =
      textFromSelectors([
        "h1",
        ".pv-text-details__left-panel h1",
        ".text-heading-xlarge",
        ".artdeco-entity-lockup__title",
      ]) ||
      title ||
      (slug ? slug.replace(/-/g, " ") : null);
    const avatar =
      firstHttpImage([
        "img.pv-top-card-profile-picture__image--show",
        "img.pv-top-card-profile-picture__image",
        ".pv-top-card-profile-picture img",
        "img.profile-photo-edit__preview",
        "button.pv-top-card-profile-picture img",
        ".profile-photo-edit__preview",
        "img[class*='profile-picture']",
        "img[alt*='profile photo' i]",
        "img[alt*='profile picture' i]",
      ]) || null;
    // Prefer DOM avatar over generic og:image (often company/logo/banner).
    if (avatar && isLinkedInCdnImageUrl(avatar)) {
      previewImageUrl = avatar;
    } else if (avatar && isHttpUrl(avatar)) {
      previewImageUrl = avatar;
    } else if (previewImageUrl && isLinkedInCdnImageUrl(previewImageUrl)) {
      // keep og when it is already a licdn media URL
    } else {
      previewImageUrl = previewImageUrl && isHttpUrl(previewImageUrl) ? previewImageUrl : null;
    }
  } else if (kind === "company") {
    title = title || textFromSelectors(["h1", ".org-top-card-summary__title"]);
    previewImageUrl =
      previewImageUrl ||
      firstHttpImage([
        ".org-top-card-primary-content__logo",
        "img.org-top-card-primary-content__logo",
        ".org-top-card img",
      ]);
  } else if (kind === "job") {
    title =
      title ||
      textFromSelectors([
        ".job-details-jobs-unified-top-card__job-title",
        "h1.t-24",
        "h1",
      ]);
    const company = textFromSelectors([
      ".job-details-jobs-unified-top-card__company-name",
      ".job-details-jobs-unified-top-card__primary-description-container a",
    ]);
    if (title && company && !title.includes(company)) {
      title = `${title} · ${company}`;
    }
    previewImageUrl =
      previewImageUrl ||
      firstHttpImage([
        ".job-details-jobs-unified-top-card__company-logo img",
        ".jobs-company img",
      ]);
  } else if (kind === "post") {
    title =
      title ||
      textFromSelectors([
        ".update-components-actor__title span[aria-hidden='true']",
        ".feed-shared-actor__name",
        "h1",
      ]);
    const snippet = textFromSelectors([
      ".feed-shared-update-v2__description",
      ".update-components-text",
      ".feed-shared-text",
    ]);
    if (snippet) {
      const short = snippet.length > 80 ? `${snippet.slice(0, 77)}...` : snippet;
      title = title ? `${title}: ${short}` : short;
    }
    previewImageUrl =
      previewImageUrl ||
      firstHttpImage([
        ".update-components-image img",
        ".feed-shared-image img",
        ".feed-shared-update-v2 img",
      ]);
  }

  return { title, previewImageUrl, enricher: `linkedin:${kind}` };
}

function imageUrlFromImgNode(node: HTMLImageElement): string | null {
  const srcset = node.getAttribute("srcset")?.split(",")[0]?.trim().split(/\s+/)[0];
  const candidates = [srcset, node.getAttribute("src"), node.currentSrc, node.src];
  for (const raw of candidates) {
    if (!raw) {
      continue;
    }
    try {
      const absolute = new URL(raw, window.location.href).toString();
      if (isHttpUrl(absolute)) {
        return absolute;
      }
    } catch {
      // Ignore a malformed src.
    }
  }
  return null;
}

const INSTAGRAM_HANDLE = /^(?!.*\.\.)(?!\.)(?!.*\.$)[A-Za-z0-9._]{1,30}$/;

/**
 * Username and avatar from the profile column in <main>.
 * The top nav also has a "profile picture" (the logged-in account) and must be ignored.
 * Grid posts must be ignored too.
 */
function readInstagramProfileIdentity(): { handle: string | null; avatar: string | null } {
  const main = document.querySelector("main");
  if (!main) {
    return { handle: null, avatar: null };
  }
  let handle: string | null = null;
  for (const heading of main.querySelectorAll("h1, h2")) {
    const token = (heading.textContent || "")
      .replace(/\s+/g, " ")
      .trim()
      .replace(/^@/, "")
      .split(" ")[0];
    if (token && INSTAGRAM_HANDLE.test(token)) {
      handle = token;
      break;
    }
  }
  let avatar: string | null = null;
  let bestSize = 0;
  for (const img of main.querySelectorAll("img")) {
    if (!(img instanceof HTMLImageElement)) {
      continue;
    }
    if (!/profile picture/i.test(img.alt || "")) {
      continue;
    }
    if (img.closest("a[href*='/p/'], a[href*='/reel']")) {
      continue;
    }
    const box = img.getBoundingClientRect();
    const size = Math.max(box.width, box.height);
    // Suggested-account chips are smaller than the profile photo.
    if (size < 56 || size <= bestSize) {
      continue;
    }
    const url = imageUrlFromImgNode(img);
    if (!url) {
      continue;
    }
    bestSize = size;
    avatar = url;
  }
  return { handle, avatar };
}

function enrichInstagram(og: { title: string | null; previewImageUrl: string | null }): {
  title: string | null;
  previewImageUrl: string | null;
  enricher: string;
  sourceUrl?: string;
} {
  const href = window.location.href;
  const kind = detectInstagramPageKind(href);
  let title = og.title;
  let previewImageUrl = og.previewImageUrl;
  const mediaUrl = normalizeInstagramMediaUrl(href);

  const canonicalProfile = canonicalInstagramProfileUrl(href);
  if (kind !== "reel" && kind !== "post" && canonicalProfile) {
    const identity = readInstagramProfileIdentity();
    const urlHandle = canonicalProfile.split("/").filter(Boolean).pop() || "";
    // The heading in the profile column is the username people see.
    // The link stays the page's profile URL.
    const handle = identity.handle || urlHandle;
    title = handle ? `@${handle}` : title;
    previewImageUrl = identity.avatar;
    return {
      title,
      previewImageUrl,
      enricher: "instagram:profile",
      sourceUrl: canonicalProfile,
    };
  } else if (kind === "reel") {
    title = "Reel";
    const video = document.querySelector("article video, main video");
    const poster = video instanceof HTMLVideoElement ? video.getAttribute("poster") : null;
    previewImageUrl = (poster && isHttpUrl(poster) ? poster : null) || og.previewImageUrl;
  } else if (kind === "post") {
    const article = document.querySelector("article");
    const img = article?.querySelector("img");
    const alt = (img instanceof HTMLImageElement ? img.alt : "").replace(/\s+/g, " ").trim();
    title = alt && !/^photo by /i.test(alt) ? (alt.length > 80 ? `${alt.slice(0, 77)}...` : alt) : "Post";
    const src = img instanceof HTMLImageElement ? img.currentSrc || img.getAttribute("src") || img.src : "";
    previewImageUrl = src && isHttpUrl(src) ? src : null;
  }

  return {
    title,
    previewImageUrl,
    enricher: `instagram:${kind}`,
    sourceUrl: mediaUrl || undefined,
  };
}

function enrichYouTubeNonWatch(og: { title: string | null; previewImageUrl: string | null }): {
  title: string | null;
  previewImageUrl: string | null;
  enricher: string;
  sourceUrl: string;
} {
  const href = window.location.href;
  const kind = detectYouTubePageKind(href);
  let title = og.title;
  let previewImageUrl = og.previewImageUrl;
  let sourceUrl = href;

  if (kind === "channel") {
    sourceUrl = normalizeYouTubeChannelUrl(href) || href;
    title =
      title ||
      textFromSelectors([
        "#page-header yt-formatted-string",
        "ytd-channel-name yt-formatted-string",
        "#channel-name yt-formatted-string",
        "meta[property='og:title']",
      ]);
    previewImageUrl =
      previewImageUrl ||
      firstHttpImage([
        "#page-header img",
        "#channel-header-container img",
        "ytd-c4-tabbed-header-renderer img",
        "#avatar img",
      ]);
  } else if (kind === "playlist") {
    sourceUrl = normalizeYouTubePlaylistUrl(href) || href;
    title =
      title ||
      textFromSelectors([
        "ytd-playlist-header-renderer h1",
        "#title yt-formatted-string",
        "h1 yt-formatted-string",
      ]);
    previewImageUrl =
      previewImageUrl ||
      firstHttpImage([
        "ytd-playlist-header-renderer img",
        "ytd-playlist-video-renderer img",
        "#playlist-thumbnails img",
      ]);
  }

  return { title, previewImageUrl, enricher: `youtube:${kind}`, sourceUrl };
}

function xAvatarFromDom(handle: string): string | null {
  if (!/^[A-Za-z0-9_]{1,15}$/.test(handle)) {
    return null;
  }
  const selectors = [
    'a[href$="/photo"] img',
    `[data-testid="UserAvatar-Container-${handle}"] img`,
    'img[src*="profile_images"]',
  ];
  for (const selector of selectors) {
    for (const node of document.querySelectorAll(selector)) {
      if (!(node instanceof HTMLImageElement)) {
        continue;
      }
      const raw = node.getAttribute("src") || node.currentSrc || node.src;
      if (!raw || !raw.includes("/profile_images/")) {
        continue;
      }
      try {
        const absolute = new URL(raw, window.location.href).toString();
        if (!isHttpUrl(absolute)) {
          continue;
        }
        return absolute.replace(/_(normal|mini|bigger)(\.[a-z0-9]+)$/i, "_400x400$2");
      } catch {
        // Ignore a malformed image URL.
      }
    }
  }
  return null;
}

function enrichX(og: { title: string | null; previewImageUrl: string | null }): {
  title: string | null;
  previewImageUrl: string | null;
  pageText: string | null;
  enricher: string;
  sourceUrl: string;
} {
  const href = window.location.href;
  const profileUrl = normalizeXProfileUrl(href);
  const statusUrl = normalizeXStatusUrl(href);

  if (statusUrl) {
    const tweetText =
      textFromSelectors(['article[data-testid="tweet"] [data-testid="tweetText"]']) ||
      og.title ||
      null;
    return {
      title: tweetText
        ? tweetText.length > 80
          ? `${tweetText.slice(0, 77)}...`
          : tweetText
        : og.title,
      previewImageUrl: null,
      pageText: tweetText,
      enricher: "x:status",
      sourceUrl: statusUrl,
    };
  }

  if (profileUrl) {
    const handle = profileUrl.replace("https://x.com/", "");
    const avatar =
      xAvatarFromDom(handle) ||
      (og.previewImageUrl?.includes("/profile_images/") ? og.previewImageUrl : null);
    return {
      title: `@${handle}`,
      previewImageUrl: avatar,
      pageText: null,
      enricher: "x:profile",
      sourceUrl: profileUrl,
    };
  }

  return {
    title: og.title,
    previewImageUrl: og.previewImageUrl,
    pageText: null,
    enricher: "x:other",
    sourceUrl: href,
  };
}

function boot(): void {
  if (!isExtensionContextValid()) {
    return;
  }

  /**
   * Opening the extension popup often clears window.getSelection().
   * Keep the last non-empty selection so Save selection still works.
   */
  let lastSelectedText = "";
  /** Last http(s) image under a right-click (needed when X overlays a link on photos). */
  let lastContextImageUrl: string | null = null;
  /** Watch/Shorts URL under the last right-click (feed previews are not the tab URL). */
  let lastYouTubeUrl: string | null = null;
  let lastYouTubeTitle: string | null = null;
  /** Reel/post href + cover image under the last Instagram right-click. */
  let lastInstagramMediaUrl: string | null = null;
  let lastInstagramImageUrl: string | null = null;
  let lastInstagramKind: "reel" | "post" | "profile" | null = null;
  let lastInstagramTitle: string | null = null;

  function rememberSelection(): void {
    const selectedText = window.getSelection()?.toString().trim() ?? "";
    if (selectedText) {
      lastSelectedText = selectedText;
    }
  }

  function isHttpImageUrl(value: string | null | undefined): value is string {
    return typeof value === "string" && (value.startsWith("http://") || value.startsWith("https://"));
  }

  /** Prefer the largest http(s) candidate from an img srcset. */
  function bestUrlFromSrcset(srcset: string | null | undefined, baseHref: string): string | null {
    if (!srcset?.trim()) {
      return null;
    }
    let best: { url: string; width: number } | null = null;
    for (const part of srcset.split(",")) {
      const bits = part.trim().split(/\s+/);
      const raw = bits[0];
      if (!raw) {
        continue;
      }
      let absolute: string;
      try {
        absolute = new URL(raw, baseHref).toString();
      } catch {
        continue;
      }
      if (!isHttpImageUrl(absolute)) {
        continue;
      }
      const widthToken = bits.find((b) => /^\d+w$/i.test(b));
      const width = widthToken ? Number.parseInt(widthToken, 10) : 0;
      if (!best || width >= best.width) {
        best = { url: absolute, width };
      }
    }
    return best?.url ?? null;
  }

  function absoluteHttpUrl(raw: string | null | undefined): string | null {
    if (!raw) {
      return null;
    }
    try {
      const absolute = new URL(raw, window.location.href).toString();
      return isHttpImageUrl(absolute) ? absolute : null;
    } catch {
      return null;
    }
  }

  /** Instagram often keeps the CDN URL on the attribute while .src is a blob. */
  function httpImageUrlFromImg(img: HTMLImageElement): string | null {
    const fromAttr = absoluteHttpUrl(img.getAttribute("src"));
    if (fromAttr) {
      return fromAttr;
    }
    const fromSrcset =
      bestUrlFromSrcset(img.getAttribute("srcset"), window.location.href) ||
      bestUrlFromSrcset(img.parentElement?.querySelector("source")?.getAttribute("srcset"), window.location.href);
    if (fromSrcset) {
      return fromSrcset;
    }
    const current = img.currentSrc || img.src;
    if (isHttpImageUrl(current)) {
      return current;
    }
    return cdnUrlFromMarkup(img);
  }

  function cdnUrlFromMarkup(el: Element): string | null {
    const html = el.outerHTML;
    if (!html || html.length > 250_000) {
      return null;
    }
    const matches = html.match(/https?:\/\/[^"'\\\s>]+(?:cdninstagram|fbcdn)[^"'\\\s>]*/gi);
    if (!matches || matches.length === 0) {
      return null;
    }
    const decoded = matches.map((value) => value.replace(/&amp;/g, "&").replace(/\\u0026/g, "&"));
    decoded.sort((a, b) => b.length - a.length);
    return decoded.find((value) => isHttpImageUrl(value)) ?? null;
  }

  function imageUrlFromElement(el: Element | null): string | null {
    if (!el) {
      return null;
    }
    if (el instanceof HTMLVideoElement) {
      const poster = el.getAttribute("poster");
      return isHttpImageUrl(poster) ? poster : null;
    }
    if (el instanceof HTMLImageElement) {
      return httpImageUrlFromImg(el);
    }

    // Reel tiles: prefer video[poster] over the largest decorative img.
    const nestedVideo = el.querySelector("video[poster]");
    if (nestedVideo) {
      const poster = nestedVideo.getAttribute("poster");
      if (isHttpImageUrl(poster)) {
        return poster;
      }
    }

    // Prefer the largest CDN image inside the tile (Instagram nests several imgs).
    const images = el.querySelectorAll("img");
    let best: { url: string; area: number } | null = null;
    for (const node of images) {
      if (!(node instanceof HTMLImageElement)) {
        continue;
      }
      const url = httpImageUrlFromImg(node);
      if (!url) {
        continue;
      }
      const area = Math.max(node.naturalWidth, 1) * Math.max(node.naturalHeight, 1);
      if (!best || area >= best.area) {
        best = { url, area };
      }
    }
    if (best) {
      return best.url;
    }
    return null;
  }

  function pinterestPinUrlFromImg(img: HTMLImageElement): string | null {
    const url = httpImageUrlFromImg(img);
    if (!url || !isPinterestCdnImageUrl(url)) {
      return null;
    }
    return preferPinterestCloseupUrl(url);
  }

  function pinterestPinUrlFromBackground(el: Element): string | null {
    try {
      const style = window.getComputedStyle(el).backgroundImage || "";
      const match = style.match(/url\((['"]?)(https?:\/\/[^)'"]+)\1\)/i);
      const raw = match?.[2];
      if (!raw || !isPinterestCdnImageUrl(raw)) {
        return null;
      }
      return preferPinterestCloseupUrl(raw);
    } catch {
      return null;
    }
  }

  /** Feed pins sit under link overlays; pick the smallest pinimg box under the cursor. */
  function rememberPinterestContextImage(event: MouseEvent): void {
    lastContextImageUrl = null;
    const x = event.clientX;
    const y = event.clientY;
    const best: { url: string | null; area: number } = { url: null, area: Infinity };

    const consider = (url: string | null, el: Element) => {
      if (!url) {
        return;
      }
      const rect = el.getBoundingClientRect();
      if (rect.width < 24 || rect.height < 24) {
        return;
      }
      if (x < rect.left - 1 || x > rect.right + 1 || y < rect.top - 1 || y > rect.bottom + 1) {
        return;
      }
      const area = rect.width * rect.height;
      if (area < best.area) {
        best.url = url;
        best.area = area;
      }
    };

    for (const img of document.querySelectorAll("img")) {
      if (!(img instanceof HTMLImageElement)) {
        continue;
      }
      consider(pinterestPinUrlFromImg(img), img);
    }

    const path = typeof event.composedPath === "function" ? event.composedPath() : [];
    for (const node of path) {
      if (!(node instanceof Element)) {
        continue;
      }
      consider(pinterestPinUrlFromBackground(node), node);
      if (node instanceof HTMLImageElement) {
        consider(pinterestPinUrlFromImg(node), node);
      }
    }

    lastContextImageUrl = best.url;
  }

  function rememberContextImage(event: MouseEvent): void {
    if (isPinterestHost(window.location.hostname)) {
      rememberPinterestContextImage(event);
      return;
    }

    lastContextImageUrl = null;

    const path = typeof event.composedPath === "function" ? event.composedPath() : [];
    for (const node of path) {
      if (!(node instanceof Element)) {
        continue;
      }
      const fromNode = imageUrlFromElement(node);
      if (fromNode) {
        lastContextImageUrl = fromNode;
        return;
      }
    }

    const atPoint = document.elementFromPoint(event.clientX, event.clientY);
    lastContextImageUrl = imageUrlFromElement(atPoint);
  }

  function coverFromOpenViewer(): string | null {
    const article = document.querySelector("article");
    if (article) {
      const fromArticle = imageUrlFromElement(article) || cdnUrlFromMarkup(article);
      if (fromArticle && !fromArticle.includes("s150x150")) {
        return fromArticle;
      }
    }
    const video = document.querySelector("article video, main video, video");
    if (video instanceof HTMLVideoElement) {
      const poster = absoluteHttpUrl(video.getAttribute("poster"));
      if (poster) {
        return poster;
      }
    }
    return null;
  }

  function captionFromScope(scope: Element | null): string | null {
    const img = scope instanceof HTMLImageElement ? scope : scope?.querySelector("img");
    const alt = (img instanceof HTMLImageElement ? img.alt : "")
      .replace(/\s+/g, " ")
      .trim();
    if (!alt || /^photo by /i.test(alt) || /profile picture/i.test(alt)) {
      return null;
    }
    return alt.length > 80 ? `${alt.slice(0, 77)}...` : alt;
  }

  function backgroundImageUrl(el: Element | null): string | null {
    if (!el) {
      return null;
    }
    const style = el.getAttribute("style") || "";
    const match = style.match(/url\((['"]?)(https?:\/\/[^)'"]+)\1\)/i);
    return match?.[2] && isHttpImageUrl(match[2]) ? match[2] : null;
  }

  function coverNearAnchor(anchor: HTMLAnchorElement): string | null {
    let node: Element | null = anchor;
    for (let depth = 0; depth < 5 && node; depth += 1) {
      const found =
        imageUrlFromElement(node) || backgroundImageUrl(node) || cdnUrlFromMarkup(node);
      if (found && !found.includes("s150x150")) {
        return found;
      }
      node = node.parentElement;
    }
    return null;
  }

  function absoluteHref(anchor: HTMLAnchorElement): string | null {
    const href = anchor.href || anchor.getAttribute("href") || "";
    if (!href) {
      return null;
    }
    try {
      return new URL(href, window.location.href).toString();
    } catch {
      return null;
    }
  }

  function rectHits(el: Element, x: number, y: number): boolean {
    const rect = el.getBoundingClientRect();
    if (rect.width < 2 || rect.height < 2) {
      return false;
    }
    return x >= rect.left - 1 && x <= rect.right + 1 && y >= rect.top - 1 && y <= rect.bottom + 1;
  }

  /** Reel/Clip badge, a <video>, or the profile Reels tab — not only an href of /reel/. */
  function tileMarkedAsReel(root: Element | null): boolean {
    if (!root) {
      return false;
    }
    if (root.querySelector("video")) {
      return true;
    }
    const labeled = root.querySelectorAll("[aria-label]");
    for (const node of labeled) {
      const label = (node.getAttribute("aria-label") || "").trim().toLowerCase();
      if (label.length <= 32 && (/\breel/.test(label) || /\bclip/.test(label))) {
        return true;
      }
    }
    return false;
  }

  function profileReelsTabActive(): boolean {
    try {
      if (/\/reels\/?$/i.test(new URL(window.location.href).pathname)) {
        return true;
      }
    } catch {
      // Ignore a malformed location.
    }
    const selected = document.querySelectorAll('[aria-selected="true"], a[aria-current="page"]');
    for (const node of selected) {
      const href = node instanceof HTMLAnchorElement ? node.pathname : "";
      const label = (node.getAttribute("aria-label") || node.textContent || "").replace(/\s+/g, " ").trim().toLowerCase();
      if (/\/reels\/?$/i.test(href) || label === "reels") {
        return true;
      }
    }
    return false;
  }

  function mediaAnchorsIn(root: Element): HTMLAnchorElement[] {
    const found: HTMLAnchorElement[] = [];
    const consider = (anchor: Element) => {
      if (!(anchor instanceof HTMLAnchorElement)) {
        return;
      }
      const href = absoluteHref(anchor);
      if (href && normalizeInstagramMediaUrl(href)) {
        found.push(anchor);
      }
    };
    consider(root);
    root.querySelectorAll("a[href]").forEach(consider);
    return found;
  }

  /**
   * Grid cells often put the photo beside the link, not inside it.
   * A cell with exactly one reel/post link is that tile, even when the
   * click lands on the image rather than the anchor box.
   */
  function mediaAnchorAt(x: number, y: number, start: Element | null): HTMLAnchorElement | null {
    let node: Element | null = start;
    for (let depth = 0; depth < 8 && node && node !== document.body; depth += 1) {
      const scope = node.parentElement;
      if (!scope) {
        break;
      }
      const mediaAnchors = mediaAnchorsIn(scope);
      if (mediaAnchors.length === 1) {
        const rect = scope.getBoundingClientRect();
        if (rect.width > 0 && rect.width < 800 && rect.height > 0 && rect.height < 900) {
          return mediaAnchors[0];
        }
      }
      const hits = mediaAnchors.filter((anchor) => rectHits(anchor, x, y));
      if (hits.length >= 1) {
        hits.sort((a, b) => {
          const ar = a.getBoundingClientRect();
          const br = b.getBoundingClientRect();
          return ar.width * ar.height - br.width * br.height;
        });
        return hits[0];
      }
      node = scope;
    }
    return null;
  }

  function classifyClickedMedia(anchor: HTMLAnchorElement, href: string): { url: string; kind: "reel" | "post" } {
    const mediaUrl = normalizeInstagramMediaUrl(href) || href;
    const around = anchor.parentElement?.parentElement || anchor.parentElement || anchor;
    const reel =
      instagramMediaLabel(mediaUrl) === "Reel" ||
      tileMarkedAsReel(anchor) ||
      tileMarkedAsReel(anchor.parentElement) ||
      tileMarkedAsReel(around) ||
      profileReelsTabActive();
    if (reel) {
      return {
        url: normalizeInstagramReelUrl(mediaUrl) || postUrlAsReelUrl(mediaUrl) || mediaUrl,
        kind: "reel",
      };
    }
    return { url: normalizeInstagramPostUrl(mediaUrl) || mediaUrl, kind: "post" };
  }

  function profilePictureFromElements(elements: Element[]): string | null {
    for (const el of elements) {
      const img = el instanceof HTMLImageElement ? el : el.closest("img");
      if (!(img instanceof HTMLImageElement)) {
        continue;
      }
      // Nav avatar lives outside <main> and belongs to the logged-in account.
      if (!img.closest("main")) {
        continue;
      }
      if (!/profile picture/i.test(img.alt || "")) {
        continue;
      }
      if (img.closest("a[href*='/p/'], a[href*='/reel']")) {
        continue;
      }
      const box = img.getBoundingClientRect();
      if (Math.max(box.width, box.height) < 56) {
        continue;
      }
      return imageUrlFromImgNode(img);
    }
    return null;
  }

  function instagramMenuMode(event: MouseEvent): "image" | "link" {
    const path = typeof event.composedPath === "function" ? event.composedPath() : [];
    const elements = path.filter((node): node is Element => node instanceof Element);
    const atPoint = document.elementFromPoint(event.clientX, event.clientY);
    if (atPoint) {
      elements.push(atPoint);
    }
    const anchor = mediaAnchorAt(event.clientX, event.clientY, atPoint || elements[0] || null);
    if (anchor) {
      const href = absoluteHref(anchor);
      if (href) {
        return classifyClickedMedia(anchor, href).kind === "reel" ? "link" : "image";
      }
    }
    if (profilePictureFromElements(elements)) {
      return "link";
    }
    const pageLabel = instagramMediaLabel(window.location.href);
    if (pageLabel === "Post") {
      return "image";
    }
    if (pageLabel === "Reel") {
      return "link";
    }
    if (elements.some((el) => el instanceof HTMLImageElement || Boolean(el.closest("img")))) {
      return "image";
    }
    return "link";
  }

  let lastInstagramMenuMode: "image" | "link" | null = null;

  function syncInstagramMenu(event: MouseEvent): void {
    if (!isExtensionContextValid() || !isInstagramHost(window.location.hostname)) {
      return;
    }
    const mode = instagramMenuMode(event);
    if (mode === lastInstagramMenuMode) {
      return;
    }
    lastInstagramMenuMode = mode;
    void chrome.runtime.sendMessage({ type: "SET_INSTAGRAM_MENU", mode } satisfies ExtensionRequest);
  }

  function rememberInstagramTarget(event: MouseEvent): void {
    lastInstagramMediaUrl = null;
    lastInstagramImageUrl = null;
    lastInstagramKind = null;
    lastInstagramTitle = null;
    if (!isInstagramHost(window.location.hostname)) {
      return;
    }

    const path = typeof event.composedPath === "function" ? event.composedPath() : [];
    const elements = path.filter((node): node is Element => node instanceof Element);
    const atPoint = document.elementFromPoint(event.clientX, event.clientY);
    if (atPoint) {
      elements.push(atPoint);
    }

    const anchor = mediaAnchorAt(event.clientX, event.clientY, atPoint || elements[0] || null);
    if (anchor) {
      const href = absoluteHref(anchor);
      if (href && normalizeInstagramMediaUrl(href)) {
        const classified = classifyClickedMedia(anchor, href);
        lastInstagramMediaUrl = classified.url;
        lastInstagramKind = classified.kind;
        // Cover is the clicked tile, not the profile header (first img on the page).
        const clickedImg = elements.find((el): el is HTMLImageElement => el instanceof HTMLImageElement);
        lastInstagramImageUrl =
          (clickedImg ? imageUrlFromImgNode(clickedImg) : null) ||
          coverNearAnchor(anchor) ||
          imageUrlFromElement(anchor);
        if (lastInstagramImageUrl?.includes("s150x150")) {
          const larger = imageUrlFromElement(anchor);
          lastInstagramImageUrl =
            larger && !larger.includes("s150x150") ? larger : lastInstagramImageUrl;
        }
        const alt = clickedImg?.alt || "";
        lastInstagramTitle =
          alt && !/profile picture/i.test(alt)
            ? captionFromScope(clickedImg ?? null)
            : captionFromScope(anchor);
        return;
      }
    }

    const avatar = profilePictureFromElements(elements);
    if (avatar) {
      const profileUrl = canonicalInstagramProfileUrl(window.location.href);
      const identity = readInstagramProfileIdentity();
      const urlHandle = profileUrl?.split("/").filter(Boolean).pop() || "";
      const handle = identity.handle || urlHandle;
      lastInstagramMediaUrl = profileUrl;
      lastInstagramKind = "profile";
      lastInstagramImageUrl = identity.avatar || avatar;
      lastInstagramTitle = handle ? `@${handle}` : null;
      return;
    }

    // Opened reel/post with no grid tile under the cursor.
    const pageMedia = normalizeInstagramMediaUrl(window.location.href);
    if (pageMedia) {
      const pageIsReel =
        instagramMediaLabel(pageMedia) === "Reel" ||
        tileMarkedAsReel(document.querySelector("article"));
      lastInstagramMediaUrl = pageIsReel
        ? normalizeInstagramReelUrl(pageMedia) || postUrlAsReelUrl(pageMedia) || pageMedia
        : pageMedia;
      lastInstagramKind = pageIsReel ? "reel" : "post";
      lastInstagramImageUrl = lastContextImageUrl || coverFromOpenViewer();
      lastInstagramTitle = captionFromScope(document.querySelector("article"));
    }
    // Profile grid clicks that did not resolve a tile must not fall back to a random CDN image.
    // Saving that image as the profile avatar (or as Images) is what mis-filed reels.
  }

  const YOUTUBE_CARD_SELECTOR = [
    "ytd-rich-item-renderer",
    "ytd-video-renderer",
    "ytd-compact-video-renderer",
    "ytd-grid-video-renderer",
    "ytd-reel-item-renderer",
    "ytd-playlist-video-renderer",
    "ytd-rich-grid-media",
    "ytd-thumbnail",
  ].join(", ");

  function youtubeUrlFromAnchor(anchor: Element | null): string | null {
    if (!(anchor instanceof HTMLAnchorElement)) {
      return null;
    }
    const href = anchor.href || anchor.getAttribute("href") || "";
    if (!href) {
      return null;
    }
    try {
      return normalizeYouTubeWatchUrl(new URL(href, window.location.href).toString());
    } catch {
      return null;
    }
  }

  function cleanYouTubeTitle(raw: string | null | undefined): string | null {
    const text = raw?.replace(/\s+/g, " ").trim() ?? "";
    if (!text) {
      return null;
    }
    const stripped = text.replace(/\s*[-–]\s*YouTube\s*$/i, "").trim();
    if (!stripped || /^youtube$/i.test(stripped)) {
      return null;
    }
    return stripped;
  }

  function titleFromScope(scope: Element | null): string | null {
    if (!scope) {
      return null;
    }
    const titled = scope.querySelector(
      "#video-title, a#video-title-link, yt-formatted-string#video-title, h1 yt-formatted-string, #shorts-title, ytd-reel-player-overlay-renderer h2",
    );
    const fromText = cleanYouTubeTitle(titled?.textContent);
    if (fromText) {
      return fromText;
    }
    const labelled = scope.querySelector("[aria-label]");
    return cleanYouTubeTitle(labelled?.getAttribute("aria-label"));
  }

  function titleFromPage(): string | null {
    return (
      titleFromScope(document.querySelector("ytd-watch-metadata, ytd-reel-player-overlay-renderer")) ||
      cleanYouTubeTitle(document.title)
    );
  }

  function rememberYouTubeTarget(event: MouseEvent): void {
    if (!isYouTubeHost(window.location.hostname)) {
      lastYouTubeUrl = null;
      lastYouTubeTitle = null;
      return;
    }

    const path = typeof event.composedPath === "function" ? event.composedPath() : [];
    const elements = path.filter((node): node is Element => node instanceof Element);
    const atPoint = document.elementFromPoint(event.clientX, event.clientY);
    if (atPoint) {
      elements.push(atPoint);
    }

    const onPlayer = elements.some((el) =>
      Boolean(el.closest("#movie_player, #shorts-player, ytd-player, .html5-video-player")),
    );
    const pageVideo = normalizeYouTubeWatchUrl(window.location.href);
    if (onPlayer && pageVideo) {
      lastYouTubeUrl = pageVideo;
      lastYouTubeTitle = titleFromPage();
      return;
    }

    for (const el of elements) {
      const card = el.closest(YOUTUBE_CARD_SELECTOR);
      const scoped =
        youtubeUrlFromAnchor(card?.querySelector('a[href*="/watch"], a[href*="/shorts/"]') ?? null) ||
        youtubeUrlFromAnchor(el.closest('a[href*="/watch"], a[href*="/shorts/"]'));
      if (scoped) {
        lastYouTubeUrl = scoped;
        lastYouTubeTitle = titleFromScope(card) || titleFromScope(el.closest("ytd-rich-item-renderer, ytd-video-renderer"));
        return;
      }
    }

    lastYouTubeUrl = pageVideo;
    lastYouTubeTitle = titleFromPage();
  }

  document.addEventListener("selectionchange", rememberSelection);
  document.addEventListener("mouseup", rememberSelection);
  document.addEventListener("contextmenu", rememberContextImage, true);
  document.addEventListener("contextmenu", rememberYouTubeTarget, true);
  document.addEventListener("contextmenu", rememberInstagramTarget, true);
  document.addEventListener("mouseover", syncInstagramMenu, true);
  document.addEventListener("contextmenu", syncInstagramMenu, true);
  rememberSelection();
  installXMenuCapture();

  function capturePage(): PageCapturePayload {
    rememberSelection();
    const liveSelection = window.getSelection()?.toString().trim() ?? "";
    const host = window.location.hostname;
    const og = readOpenGraphPreview(document);
    const baseTitle = document.title || window.location.href;
    let enrichedTitle = og.title;
    let previewImageUrl = og.previewImageUrl;
    let pageText: string | null = null;
    let enricher: string | null = "og";
    let sourceUrl = window.location.href;

    try {
      if (isLinkedInHost(host)) {
        const li = enrichLinkedIn(og);
        enrichedTitle = li.title;
        previewImageUrl = li.previewImageUrl;
        enricher = li.enricher;
      } else if (isInstagramHost(host)) {
        const ig = enrichInstagram(og);
        enrichedTitle = ig.title;
        // A profile photo must not fall back to the last clicked grid/reel image.
        previewImageUrl =
          ig.enricher === "instagram:profile"
            ? ig.previewImageUrl
            : ig.previewImageUrl || lastInstagramImageUrl;
        enricher = ig.enricher;
        if (ig.sourceUrl) {
          sourceUrl = ig.sourceUrl;
        }
      } else if (isYouTubeHost(host) && !normalizeYouTubeWatchUrl(sourceUrl)) {
        const yt = enrichYouTubeNonWatch(og);
        enrichedTitle = yt.title;
        previewImageUrl = yt.previewImageUrl;
        enricher = yt.enricher;
        sourceUrl = yt.sourceUrl;
      } else if (isXHost(host)) {
        const x = enrichX(og);
        enrichedTitle = x.title;
        previewImageUrl = x.previewImageUrl;
        pageText = x.pageText;
        enricher = x.enricher;
        sourceUrl = x.sourceUrl;
      }
    } catch (error) {
      console.warn(
        JSON.stringify({
          event: "page_enricher_failed",
          host,
          message: error instanceof Error ? error.message : String(error),
        }),
      );
      enricher = "og:fallback";
    }

    const faviconUrl = readSiteIcon(document);
    if (!pageText) {
      pageText = readPageTextExcerpt(document);
    }
    return {
      title: baseTitle,
      sourceUrl,
      selectedText: liveSelection || lastSelectedText,
      enrichedTitle: enrichedTitle || null,
      previewImageUrl: previewImageUrl && isHttpUrl(previewImageUrl) ? previewImageUrl : null,
      faviconUrl,
      pageText,
      enricher,
    };
  }

  chrome.runtime.onMessage.addListener(
    (
      message: ExtensionRequest,
      _sender: chrome.runtime.MessageSender,
      sendResponse: (response: ExtensionResponse) => void,
    ) => {
      if (!isExtensionContextValid()) {
        return;
      }

      if (message.type === "GET_LAST_CONTEXT_IMAGE") {
        sendResponse({ ok: true, imageUrl: lastContextImageUrl });
        return true;
      }

      if (message.type === "GET_LAST_YOUTUBE_URL") {
        sendResponse({ ok: true, youtubeUrl: lastYouTubeUrl, youtubeTitle: lastYouTubeTitle });
        return true;
      }

      if (message.type === "GET_LAST_INSTAGRAM_TARGET") {
        sendResponse({
          ok: true,
          instagramMediaUrl: lastInstagramMediaUrl,
          instagramImageUrl: lastInstagramImageUrl,
          instagramKind: lastInstagramKind,
          instagramTitle: lastInstagramTitle,
        });
        return true;
      }

      if (message.type !== "GET_PAGE_CAPTURE") {
        return;
      }
      try {
        sendResponse({ ok: true, data: capturePage() });
      } catch (error) {
        sendResponse({
          ok: false,
          error: error instanceof Error ? error.message : "Failed to capture page data",
        });
      }
      return true;
    },
  );
}

boot();

if (window.location.origin === getWebAppOrigin() && window === window.top) {
  if (isExtensionContextValid()) {
    document.documentElement.dataset.contexoExtensionId = chrome.runtime.id;
  }
  window.addEventListener("contexo-dashboard-signed-out", () => {
    if (!isExtensionContextValid()) return;
    void chrome.runtime.sendMessage({ type: "DASHBOARD_SIGNED_OUT" } satisfies ExtensionRequest).catch(() => undefined);
  });
}
