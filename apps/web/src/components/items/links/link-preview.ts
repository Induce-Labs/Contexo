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
  // Stored tile/poster only. Broken /p/{code}/media/?size=l fallback removed —
  // dashboard enricher fills oEmbed thumbnail_url when cover is missing.
  return getLinkThumbnail(item);
}

/** True when a reel has no usable stored cover (needs oEmbed thumbnail). */
export function reelCoverNeedsLookup(item: ItemResponse): boolean {
  return instagramMediaBadge(item) === "Reel" && !getLinkThumbnail(item);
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

/** Caption shown on a reel card (saved title when real, else oEmbed caption). */
export function displayedReelCaption(
  item: ItemResponse,
  enrichedCaption?: string | null,
): string | null {
  const baseTitle = instagramReelTitle(item);
  if (!baseTitle) {
    return null;
  }
  const storedTitle = item.title?.trim() ?? "";
  const storedIsPlaceholder =
    !storedTitle ||
    storedTitle === "Reel" ||
    /^https?:\/\//i.test(storedTitle) ||
    /^(?:\(\d+\)\s*)?instagram$/i.test(storedTitle);
  return storedIsPlaceholder ? enrichedCaption || baseTitle : storedTitle;
}

/** Title the ⋯ Rename field should edit (visible caption, not the Reel badge). */
export function displayedItemTitle(
  item: ItemResponse,
  reelCaptions: Record<string, string>,
): string {
  const reelCaption = displayedReelCaption(item, reelCaptions[item.id]);
  if (reelCaption) {
    return reelCaption;
  }
  return item.title?.trim() || "";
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

/**
 * Profile photos use the `-19` CDN bucket. Post and reel frames use `-15`.
 * A loose `/t51./` check treated grid posts as avatars.
 */
export function looksLikeInstagramProfilePic(url: string): boolean {
  try {
    const parsed = new URL(url);
    const host = parsed.hostname.toLowerCase();
    if (
      !(
        host.includes("cdninstagram") ||
        host.includes("fbcdn") ||
        host.endsWith(".instagram.com") ||
        host === "instagram.com"
      )
    ) {
      return false;
    }
    const path = `${parsed.pathname}${parsed.search}`;
    if (/\/t51\.\d+-15\//i.test(path)) {
      return false;
    }
    return /\/t51\.\d+-19\//i.test(path) || /profile_pic/i.test(path);
  } catch {
    return false;
  }
}

export function linkedInProfileFromItem(
  item: ItemResponse,
): { slug: string; name: string; photo: string | null } | null {
  if (item.content_type !== "link" || item.source_section !== "linkedin" || !item.source_url) {
    return null;
  }
  try {
    const match = new URL(item.source_url).pathname.match(/^\/in\/([A-Za-z0-9_-]+)\/?/i);
    if (!match) {
      return null;
    }
    const slug = match[1];
    const rawTitle = item.title?.trim() ?? "";
    const name =
      !rawTitle || /^https?:\/\//i.test(rawTitle) || /^linkedin$/i.test(rawTitle)
        ? slug.replace(/-/g, " ")
        : rawTitle;
    const thumb = getLinkThumbnail(item);
    const photo = thumb && looksLikeLinkedInProfilePic(thumb) ? thumb : null;
    return { slug, name, photo };
  } catch {
    return null;
  }
}

export function looksLikeLinkedInProfilePic(url: string): boolean {
  try {
    const host = new URL(url).hostname.toLowerCase();
    return (
      host === "media.licdn.com" ||
      host.endsWith(".licdn.com") ||
      host.endsWith(".linkedin.com")
    );
  } catch {
    return false;
  }
}
