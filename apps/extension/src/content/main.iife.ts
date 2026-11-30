import type { ExtensionRequest, ExtensionResponse, PageCapturePayload } from "../shared/messages";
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

  document.addEventListener("selectionchange", rememberSelection);
  document.addEventListener("mouseup", rememberSelection);
  document.addEventListener("contextmenu", rememberContextImage, true);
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
