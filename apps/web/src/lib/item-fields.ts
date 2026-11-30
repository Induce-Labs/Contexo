/**
 * Typed accessors for overloaded `extracted_text` by content_type.
 * Cards must call only the helper for their own type.
 */

import type { ItemResponse } from "@/lib/api";

function isHttpsUrl(value: string): boolean {
  return /^https:\/\/.+/i.test(value);
}

/** Body text for text items only. */
export function getTextBody(item: ItemResponse): string | null {
  if (item.content_type !== "text") {
    return null;
  }
  const body = item.extracted_text?.trim() ?? "";
  return body || null;
}

/**
 * Image file URL for image items only.
 * Prefer stored CDN/file URL in extracted_text, then non-page source_url.
 */
export function getImageUrl(item: ItemResponse): string | null {
  if (item.content_type !== "image") {
    return null;
  }
  const stored = item.extracted_text?.trim() ?? "";
  if (stored && isHttpsUrl(stored)) {
    return stored;
  }
  const source = item.source_url?.trim() ?? "";
  if (source && isHttpsUrl(source) && !/instagram\.com\/p\//i.test(source)) {
    return source;
  }
  return null;
}

/** Thumbnail / preview image URL for link items only (stored in extracted_text). */
export function getLinkThumbnail(item: ItemResponse): string | null {
  if (item.content_type !== "link") {
    return null;
  }
  const raw = item.extracted_text?.trim() ?? "";
  return raw && isHttpsUrl(raw) ? raw : null;
}

export function filenameFromUrl(url: string, fallback: string): string {
  try {
    const pathname = new URL(url).pathname;
    const last = pathname.split("/").filter(Boolean).pop();
    if (last && /\.[a-z0-9]{2,5}$/i.test(last)) {
      return decodeURIComponent(last);
    }
  } catch {
    // Fall through.
  }
  const safe = fallback.replace(/[^\w.\-]+/g, "_").slice(0, 80);
  return safe || "image";
}

export function formatImageBadgeFromUrl(url: string): string | null {
  try {
    const pathname = new URL(url).pathname;
    const ext = pathname.split(".").pop()?.toLowerCase();
    if (!ext || ext.length > 4) return null;
    if (["jpg", "jpeg", "png", "gif", "webp", "avif", "svg"].includes(ext)) {
      return ext === "jpeg" ? "JPG" : ext.toUpperCase();
    }
  } catch {
    return null;
  }
  return null;
}

/** Instagram/LinkedIn CDN often blocks hotlinking; route those hosts through the image proxy. */
export function displayImageSrc(url: string): string {
  try {
    const host = new URL(url).hostname.toLowerCase();
    const needsProxy =
      host === "cdninstagram.com" ||
      host.endsWith(".cdninstagram.com") ||
      host === "fbcdn.net" ||
      host.endsWith(".fbcdn.net") ||
      host.endsWith(".instagram.com") ||
      host === "media.licdn.com" ||
      host.endsWith(".licdn.com");
    if (needsProxy) {
      return `/api/image-proxy?url=${encodeURIComponent(url)}`;
    }
  } catch {
    return url;
  }
  return url;
}
