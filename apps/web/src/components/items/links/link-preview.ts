import type { ItemResponse } from "@/lib/api";
import { getLinkThumbnail } from "@/lib/item-fields";

export function youtubePreview(item: ItemResponse): { title: string; thumbnail: string | null } | null {
  if (item.content_type !== "link" || item.source_section !== "youtube") {
    return null;
  }
  const rawTitle = item.title?.trim() ?? "";
  const title =
    !rawTitle || /^https?:\/\//i.test(rawTitle) || /^youtube$/i.test(rawTitle)
      ? "YouTube video"
      : rawTitle;
  return { title, thumbnail: getLinkThumbnail(item) };
}

export function isXAvatarUrl(value: string): boolean {
  try {
    const url = new URL(value);
    const host = url.hostname.toLowerCase();
    return (
      (host === "pbs.twimg.com" || host.endsWith(".twimg.com")) &&
      url.pathname.includes("/profile_images/")
    );
  } catch {
    return false;
  }
}

export function xProfilePreview(item: ItemResponse): { username: string; photo: string | null } | null {
  if (item.content_type !== "link" || item.source_section !== "x" || !item.source_url) {
    return null;
  }
  try {
    const match = new URL(item.source_url).pathname.match(/^\/([A-Za-z0-9_]+)\/?$/);
    if (!match) return null;
    const thumb = getLinkThumbnail(item);
    const photo = thumb && isXAvatarUrl(thumb) ? thumb : null;
    return { username: `@${match[1]}`, photo };
  } catch {
    return null;
  }
}

export function genericLinkPreview(item: ItemResponse): { title: string; thumbnail: string } | null {
  if (item.content_type !== "link") {
    return null;
  }
  const thumbnail = getLinkThumbnail(item);
  if (!thumbnail) {
    return null;
  }
  const rawTitle = item.title?.trim() ?? "";
  const title =
    !rawTitle || /^https?:\/\//i.test(rawTitle) ? item.source_domain || "Link" : rawTitle;
  return { title, thumbnail };
}

export function reelShortcode(sourceUrl: string): string | null {
  try {
    const match = new URL(sourceUrl).pathname.match(/\/(?:reel|reels)\/([A-Za-z0-9_-]+)/i);
    return match?.[1] ?? null;
  } catch {
    return null;
  }
}

export function instagramMediaBadge(item: ItemResponse): "Reel" | "Post" | null {
  if (item.content_type !== "link" || item.source_section !== "instagram" || !item.source_url) {
    return null;
  }
  try {
    const path = new URL(item.source_url).pathname;
    if (/^\/(reel|reels)\//i.test(path)) {
      return "Reel";
    }
    if (/^\/p\//i.test(path)) {
      return "Post";
    }
  } catch {
    return null;
  }
  return null;
}

export function instagramReelCover(item: ItemResponse): string | null {
  if (instagramMediaBadge(item) !== "Reel" || !item.source_url) {
    return null;
  }
  const stored = getLinkThumbnail(item);
  if (stored) {
    return stored;
  }
  const code = reelShortcode(item.source_url);
  if (!code) {
    return null;
  }
  return `https://www.instagram.com/p/${code}/media/?size=l`;
}

export function reelTitleNeedsLookup(item: ItemResponse): boolean {
  if (instagramMediaBadge(item) !== "Reel" || !item.source_url) {
    return false;
  }
  const raw = item.title?.trim() ?? "";
  return (
    !raw ||
    raw === "Reel" ||
    /^https?:\/\//i.test(raw) ||
    /^(?:\(\d+\)\s*)?instagram$/i.test(raw)
  );
}

export function instagramReelTitle(item: ItemResponse): string | null {
  if (instagramMediaBadge(item) !== "Reel") {
    return null;
  }
  const raw = item.title?.trim() ?? "";
  if (!raw || raw === "Reel" || /^https?:\/\//i.test(raw) || /^(?:\(\d+\)\s*)?instagram$/i.test(raw)) {
    return "Reel";
  }
  return raw;
}

export function instagramProfileHandleFromItem(item: ItemResponse): string | null {
  if (item.content_type !== "link" || item.source_section !== "instagram" || !item.source_url) {
    return null;
  }
  try {
    const parts = new URL(item.source_url).pathname.split("/").filter(Boolean);
    if (parts.length !== 1) {
      return null;
    }
    const handle = parts[0];
    if (!/^(?!.*\.\.)(?!\.)(?!.*\.$)[A-Za-z0-9._]{1,30}$/.test(handle)) {
      return null;
    }
    const reserved = new Set([
      "p",
      "reel",
      "reels",
      "stories",
      "explore",
      "accounts",
      "direct",
      "about",
      "legal",
      "developer",
      "directory",
      "web",
    ]);
    if (reserved.has(handle.toLowerCase())) {
      return null;
    }
    return handle;
  } catch {
    return null;
  }
}
