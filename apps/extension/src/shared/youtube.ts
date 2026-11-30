/** YouTube host + watch/Shorts/channel/playlist URL helpers for the extension. */

export type YouTubePageKind = "watch" | "channel" | "playlist" | "other";

export function isYouTubeHost(hostname: string): boolean {
  const host = hostname.toLowerCase();
  return (
    host === "youtu.be" ||
    host === "www.youtu.be" ||
    host === "youtube.com" ||
    host === "www.youtube.com" ||
    host === "m.youtube.com" ||
    host.endsWith(".youtube.com")
  );
}

export function isYouTubeTabUrl(url: string | undefined): boolean {
  if (!url) {
    return false;
  }
  try {
    return isYouTubeHost(new URL(url).hostname);
  } catch {
    return false;
  }
}

/** Canonical watch / Shorts URL for Links → YouTube classification. */
export function normalizeYouTubeWatchUrl(href: string): string | null {
  let parsed: URL;
  try {
    parsed = new URL(href);
  } catch {
    return null;
  }
  if (!isYouTubeHost(parsed.hostname)) {
    return null;
  }

  const host = parsed.hostname.toLowerCase();
  if (host === "youtu.be" || host === "www.youtu.be") {
    const id = parsed.pathname.replace(/^\//, "").split("/")[0];
    if (!id) {
      return null;
    }
    return `https://www.youtube.com/watch?v=${encodeURIComponent(id)}`;
  }

  // /shorts/ID, /@handle/shorts/ID, trailing slash / query ok
  const shortsMatch = parsed.pathname.match(/\/shorts\/([A-Za-z0-9_-]+)/);
  if (shortsMatch) {
    return `https://www.youtube.com/shorts/${shortsMatch[1]}`;
  }

  const embedMatch = parsed.pathname.match(/\/embed\/([A-Za-z0-9_-]+)/);
  if (embedMatch) {
    return `https://www.youtube.com/watch?v=${encodeURIComponent(embedMatch[1])}`;
  }

  const liveMatch = parsed.pathname.match(/\/live\/([A-Za-z0-9_-]+)/);
  if (liveMatch) {
    return `https://www.youtube.com/watch?v=${encodeURIComponent(liveMatch[1])}`;
  }

  const videoId = parsed.searchParams.get("v");
  if (videoId) {
    return `https://www.youtube.com/watch?v=${encodeURIComponent(videoId)}`;
  }

  return null;
}

/** Canonical channel URL when the page is a channel (not a video). */
export function normalizeYouTubeChannelUrl(href: string): string | null {
  if (normalizeYouTubeWatchUrl(href)) {
    return null;
  }
  let parsed: URL;
  try {
    parsed = new URL(href);
  } catch {
    return null;
  }
  if (!isYouTubeHost(parsed.hostname)) {
    return null;
  }

  const channelMatch = parsed.pathname.match(/^\/channel\/([A-Za-z0-9_-]+)/);
  if (channelMatch) {
    return `https://www.youtube.com/channel/${channelMatch[1]}`;
  }

  const handleMatch = parsed.pathname.match(/^\/@([A-Za-z0-9._-]+)/);
  if (handleMatch) {
    return `https://www.youtube.com/@${handleMatch[1]}`;
  }

  const customMatch = parsed.pathname.match(/^\/(c|user)\/([A-Za-z0-9._-]+)/);
  if (customMatch) {
    return `https://www.youtube.com/${customMatch[1]}/${customMatch[2]}`;
  }

  return null;
}

/** Canonical playlist URL when list= is present (and not only a watch page). */
export function normalizeYouTubePlaylistUrl(href: string): string | null {
  let parsed: URL;
  try {
    parsed = new URL(href);
  } catch {
    return null;
  }
  if (!isYouTubeHost(parsed.hostname)) {
    return null;
  }

  if (parsed.pathname.startsWith("/playlist")) {
    const list = parsed.searchParams.get("list");
    if (list) {
      return `https://www.youtube.com/playlist?list=${encodeURIComponent(list)}`;
    }
  }

  // Prefer watch URL when both v= and list= exist; playlist-only when path is /playlist.
  if (normalizeYouTubeWatchUrl(href)) {
    return null;
  }

  const list = parsed.searchParams.get("list");
  if (list) {
    return `https://www.youtube.com/playlist?list=${encodeURIComponent(list)}`;
  }

  return null;
}

export function detectYouTubePageKind(href: string): YouTubePageKind {
  if (normalizeYouTubeWatchUrl(href)) {
    return "watch";
  }
  if (normalizeYouTubePlaylistUrl(href)) {
    return "playlist";
  }
  if (normalizeYouTubeChannelUrl(href)) {
    return "channel";
  }
  return "other";
}

export const YOUTUBE_DOCUMENT_URL_PATTERNS = [
  "*://www.youtube.com/*",
  "*://youtube.com/*",
  "*://m.youtube.com/*",
  "*://youtu.be/*",
  "*://www.youtu.be/*",
] as const;
