/** YouTube host + watch/Shorts URL helpers for the extension service worker. */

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

export const YOUTUBE_DOCUMENT_URL_PATTERNS = [
  "*://www.youtube.com/*",
  "*://youtube.com/*",
  "*://m.youtube.com/*",
  "*://youtu.be/*",
  "*://www.youtu.be/*",
] as const;
