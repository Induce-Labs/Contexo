/** Instagram host + page-kind helpers for rich page saves. */

export type InstagramPageKind = "post" | "reel" | "profile" | "other";

const INSTAGRAM_HOSTS = new Set([
  "instagram.com",
  "www.instagram.com",
  "m.instagram.com",
  "instagr.am",
]);

const RESERVED_PROFILES = new Set([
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

export const INSTAGRAM_DOCUMENT_URL_PATTERNS = [
  "*://www.instagram.com/*",
  "*://instagram.com/*",
  "*://m.instagram.com/*",
] as const;

export function isInstagramHost(hostname: string): boolean {
  const host = hostname.toLowerCase();
  return INSTAGRAM_HOSTS.has(host) || host.endsWith(".instagram.com");
}

export function isInstagramTabUrl(url: string | undefined): boolean {
  if (!url) {
    return false;
  }
  try {
    return isInstagramHost(new URL(url).hostname);
  } catch {
    return false;
  }
}

export function detectInstagramPageKind(href: string): InstagramPageKind {
  if (normalizeInstagramPostUrl(href)) {
    return "post";
  }
  if (normalizeInstagramReelUrl(href)) {
    return "reel";
  }
  let parsed: URL;
  try {
    parsed = new URL(href);
  } catch {
    return "other";
  }
  if (!isInstagramHost(parsed.hostname)) {
    return "other";
  }
  const parts = parsed.pathname.split("/").filter(Boolean);
  if (parts.length === 1 && !RESERVED_PROFILES.has(parts[0].toLowerCase())) {
    return "profile";
  }
  return "other";
}

/** Canonical reel URL. Accepts /reel/{code} and /{user}/reel/{code}. */
export function normalizeInstagramReelUrl(href: string): string | null {
  let parsed: URL;
  try {
    parsed = new URL(href);
  } catch {
    return null;
  }
  if (!isInstagramHost(parsed.hostname)) {
    return null;
  }
  const match = parsed.pathname.match(/\/(?:reel|reels)\/([A-Za-z0-9_-]+)/);
  if (!match) {
    return null;
  }
  return `https://www.instagram.com/reel/${match[1]}/`;
}

/** Canonical post URL. Accepts /p/{code} and /{user}/p/{code}. */
export function normalizeInstagramPostUrl(href: string): string | null {
  let parsed: URL;
  try {
    parsed = new URL(href);
  } catch {
    return null;
  }
  if (!isInstagramHost(parsed.hostname)) {
    return null;
  }
  const match = parsed.pathname.match(/\/p\/([A-Za-z0-9_-]+)/);
  if (!match) {
    return null;
  }
  return `https://www.instagram.com/p/${match[1]}/`;
}

/** Reel or post media URL under a grid tile / opened viewer. */
export function normalizeInstagramMediaUrl(href: string): string | null {
  return normalizeInstagramReelUrl(href) || normalizeInstagramPostUrl(href);
}

export function instagramMediaLabel(href: string): "Reel" | "Post" | null {
  if (normalizeInstagramReelUrl(href)) {
    return "Reel";
  }
  if (normalizeInstagramPostUrl(href)) {
    return "Post";
  }
  return null;
}

export function instagramProfileHandle(href: string): string | null {
  if (detectInstagramPageKind(href) !== "profile") {
    return null;
  }
  try {
    const handle = new URL(href).pathname.split("/").filter(Boolean)[0];
    return handle || null;
  } catch {
    return null;
  }
}

export function canonicalInstagramProfileUrl(href: string): string | null {
  const handle = instagramProfileHandle(href);
  if (!handle) {
    return null;
  }
  return `https://www.instagram.com/${handle}/`;
}

/** True for Instagram CDN cover/thumbnail URLs (not blob/data). */
export function isInstagramCdnImageUrl(value: string | null | undefined): value is string {
  if (typeof value !== "string" || !(value.startsWith("http://") || value.startsWith("https://"))) {
    return false;
  }
  try {
    const host = new URL(value).hostname.toLowerCase();
    return (
      host.includes("cdninstagram") ||
      host.includes("fbcdn") ||
      host.includes("instagram.com")
    );
  } catch {
    return false;
  }
}
