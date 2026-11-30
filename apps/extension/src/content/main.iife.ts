import type { ExtensionRequest, ExtensionResponse, PageCapturePayload } from "../shared/messages";
import { isYouTubeHost, normalizeYouTubeWatchUrl } from "../shared/youtube";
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

  function rememberSelection(): void {
    const selectedText = window.getSelection()?.toString().trim() ?? "";
    if (selectedText) {
      lastSelectedText = selectedText;
    }
  }

  function isHttpImageUrl(value: string | null | undefined): value is string {
    return typeof value === "string" && (value.startsWith("http://") || value.startsWith("https://"));
  }

  function imageUrlFromElement(el: Element | null): string | null {
    if (!el) {
      return null;
    }
    if (el instanceof HTMLImageElement) {
      const src = el.currentSrc || el.src;
      return isHttpImageUrl(src) ? src : null;
    }
    const nested = el.querySelector("img");
    if (nested instanceof HTMLImageElement) {
      const src = nested.currentSrc || nested.src;
      return isHttpImageUrl(src) ? src : null;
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
  rememberSelection();
  installXMenuCapture();

  function capturePage(): PageCapturePayload {
    rememberSelection();
    const liveSelection = window.getSelection()?.toString().trim() ?? "";
    return {
      title: document.title || window.location.href,
      sourceUrl: window.location.href,
      selectedText: liveSelection || lastSelectedText,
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
