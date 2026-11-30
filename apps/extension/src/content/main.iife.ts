import type { ExtensionRequest, ExtensionResponse, PageCapturePayload } from "../shared/messages";
import {
  detectInstagramPageKind,
  instagramMediaLabel,
  instagramProfileHandle,
  isInstagramHost,
  normalizeInstagramMediaUrl,
} from "../shared/instagram";
import { detectLinkedInPageKind, isLinkedInHost } from "../shared/linkedin";
import { isHttpUrl, readOpenGraphPreview } from "../shared/page-meta";
import {
  detectYouTubePageKind,
  isYouTubeHost,
  normalizeYouTubeChannelUrl,
  normalizeYouTubePlaylistUrl,
  normalizeYouTubeWatchUrl,
} from "../shared/youtube";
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
    title =
      title ||
      textFromSelectors([
        "h1",
        ".pv-text-details__left-panel h1",
        ".text-heading-xlarge",
      ]);
    previewImageUrl =
      previewImageUrl ||
      firstHttpImage([
        "img.pv-top-card-profile-picture__image--show",
        "img.pv-top-card-profile-picture__image",
        ".pv-top-card-profile-picture img",
        "img.profile-photo-edit__preview",
      ]);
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

function profileHeaderImageUrl(): string | null {
  const imgs = document.querySelectorAll("header img, img[alt*='profile picture' i]");
  for (const node of imgs) {
    if (!(node instanceof HTMLImageElement)) {
      continue;
    }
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
  }
  return null;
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

  if (kind === "profile") {
    const handle = instagramProfileHandle(href);
    title = handle ? `@${handle}` : title || textFromSelectors(["header h2", "header h1"]);
    const headerImage = profileHeaderImageUrl();
    previewImageUrl = headerImage || (previewImageUrl && isHttpUrl(previewImageUrl) ? previewImageUrl : null);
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
  let lastInstagramKind: "reel" | "post" | null = null;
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
    if (el instanceof HTMLImageElement) {
      return httpImageUrlFromImg(el);
    }
    if (el instanceof HTMLVideoElement) {
      const poster = el.getAttribute("poster");
      return isHttpImageUrl(poster) ? poster : null;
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

    const nestedVideo = el.querySelector("video[poster]");
    if (nestedVideo) {
      const poster = nestedVideo.getAttribute("poster");
      return isHttpImageUrl(poster) ? poster : null;
    }
    return null;
  }

  function rememberContextImage(event: MouseEvent): void {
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
    const img = scope?.querySelector("img");
    const alt = (img instanceof HTMLImageElement ? img.alt : "")
      .replace(/\s+/g, " ")
      .trim();
    if (!alt || /^photo by /i.test(alt)) {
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

  function instagramMenuMode(event: MouseEvent): "image" | "link" {
    const path = typeof event.composedPath === "function" ? event.composedPath() : [];
    const elements = path.filter((node): node is Element => node instanceof Element);
    const atPoint = document.elementFromPoint(event.clientX, event.clientY);
    if (atPoint) {
      elements.push(atPoint);
    }
    for (const el of elements) {
      const anchor = el.closest("a[href]");
      if (!(anchor instanceof HTMLAnchorElement) || !anchor.href) {
        continue;
      }
      const label = instagramMediaLabel(anchor.href);
      if (label === "Reel") {
        return "link";
      }
      if (label === "Post") {
        return "image";
      }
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

    for (const el of elements) {
      const anchor = el.closest("a[href]");
      if (!(anchor instanceof HTMLAnchorElement)) {
        continue;
      }
      const href = anchor.href || anchor.getAttribute("href") || "";
      if (!href) {
        continue;
      }
      let absolute: string;
      try {
        absolute = new URL(href, window.location.href).toString();
      } catch {
        continue;
      }
      const mediaUrl = normalizeInstagramMediaUrl(absolute);
      if (!mediaUrl) {
        continue;
      }
      // Grid tiles are often an empty <a> over the photo. Look at the tile, not the whole page.
      lastInstagramMediaUrl = mediaUrl;
      lastInstagramKind = instagramMediaLabel(mediaUrl) === "Reel" ? "reel" : "post";
      lastInstagramImageUrl = coverNearAnchor(anchor) || imageUrlFromElement(el);
      if (lastInstagramImageUrl?.includes("s150x150")) {
        const larger = imageUrlFromElement(anchor);
        lastInstagramImageUrl =
          larger && !larger.includes("s150x150") ? larger : lastInstagramImageUrl;
      }
      lastInstagramTitle = captionFromScope(anchor);
      return;
    }

    // Opened reel/post with no grid tile under the cursor.
    const pageMedia = normalizeInstagramMediaUrl(window.location.href);
    if (pageMedia) {
      lastInstagramMediaUrl = pageMedia;
      lastInstagramKind = instagramMediaLabel(pageMedia) === "Reel" ? "reel" : "post";
      lastInstagramImageUrl = lastContextImageUrl || coverFromOpenViewer();
      lastInstagramTitle = captionFromScope(document.querySelector("article"));
    } else {
      // Profile / feed: still photo under the cursor for Images.
      lastInstagramImageUrl = lastContextImageUrl || imageUrlFromElement(atPoint);
    }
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
        previewImageUrl = ig.previewImageUrl || lastInstagramImageUrl;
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

    return {
      title: baseTitle,
      sourceUrl,
      selectedText: liveSelection || lastSelectedText,
      enrichedTitle: enrichedTitle || null,
      previewImageUrl: previewImageUrl && isHttpUrl(previewImageUrl) ? previewImageUrl : null,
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
