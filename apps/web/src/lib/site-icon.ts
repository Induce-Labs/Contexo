/**
 * Site logos for ordinary website links.
 * Stored page icons are used when they are the site's own file.
 * Otherwise the dashboard asks `/api/site-icon`, which reads the site's
 * largest icon (SVG preferred). The old Google favicon URL is 32×32 and looks soft.
 */

const HOSTNAME =
  /^(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$/i;

export function siteIconUrl(
  sourceDomain: string | null | undefined,
  sourceUrl?: string | null,
): string | null {
  let host = sourceDomain?.trim().toLowerCase().replace(/\.$/, "") ?? "";
  if (!host && sourceUrl) {
    try {
      host = new URL(sourceUrl).hostname.toLowerCase().replace(/\.$/, "");
    } catch {
      host = "";
    }
  }
  if (!host || host.includes("..") || !HOSTNAME.test(host)) {
    return null;
  }
  return `/api/site-icon?domain=${encodeURIComponent(host)}`;
}

/** Google / DuckDuckGo favicon services return a tiny bitmap. */
export function isLowResIconServiceUrl(value: string): boolean {
  try {
    const url = new URL(value);
    const host = url.hostname.toLowerCase();
    const path = url.pathname;
    if ((host === "www.google.com" || host === "google.com") && path.includes("/s2/favicons")) {
      return true;
    }
    if (host.endsWith(".gstatic.com") && path.includes("faviconV2")) {
      return true;
    }
    if (host === "icons.duckduckgo.com") {
      return true;
    }
    return false;
  } catch {
    return false;
  }
}

/** True when a stored preview URL is a site icon rather than a page image. */
export function isSiteIconUrl(value: string): boolean {
  try {
    const url = new URL(value);
    const host = url.hostname.toLowerCase();
    const path = url.pathname.toLowerCase();
    if (host === "www.google.com" && path.includes("/s2/favicons")) {
      return true;
    }
    if (host === "icons.duckduckgo.com") {
      return true;
    }
    return path.endsWith(".ico") || path.includes("favicon") || path.includes("apple-touch-icon");
  } catch {
    return false;
  }
}
