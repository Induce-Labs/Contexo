/** X (Twitter) URL helpers for page right-click enrichment. */

const X_HOSTS = new Set([
  "x.com",
  "www.x.com",
  "twitter.com",
  "www.twitter.com",
  "mobile.twitter.com",
]);

const SKIP_HANDLES = new Set([
  "home",
  "explore",
  "search",
  "i",
  "settings",
  "messages",
  "notifications",
  "compose",
  "login",
  "signup",
  "tos",
  "privacy",
  "intent",
  "share",
  "hashtag",
]);

export function isXHost(hostname: string): boolean {
  const host = hostname.toLowerCase();
  return X_HOSTS.has(host) || host.endsWith(".x.com") || host.endsWith(".twitter.com");
}

export function isXTabUrl(url: string | undefined): boolean {
  if (!url) {
    return false;
  }
  try {
    return isXHost(new URL(url).hostname);
  } catch {
    return false;
  }
}

/** Profile URL like https://x.com/handle (not status/lists). */
export function normalizeXProfileUrl(href: string): string | null {
  let parsed: URL;
  try {
    parsed = new URL(href);
  } catch {
    return null;
  }
  if (!isXHost(parsed.hostname)) {
    return null;
  }
  const match = parsed.pathname.match(/^\/([A-Za-z0-9_]+)\/?$/);
  if (!match) {
    return null;
  }
  const handle = match[1];
  if (SKIP_HANDLES.has(handle.toLowerCase())) {
    return null;
  }
  return `https://x.com/${handle}`;
}

/** Status URL like https://x.com/handle/status/123. */
export function normalizeXStatusUrl(href: string): string | null {
  let parsed: URL;
  try {
    parsed = new URL(href);
  } catch {
    return null;
  }
  if (!isXHost(parsed.hostname)) {
    return null;
  }
  const match = parsed.pathname.match(/^\/([A-Za-z0-9_]+)\/status\/(\d+)/);
  if (!match) {
    return null;
  }
  return `https://x.com/${match[1]}/status/${match[2]}`;
}
