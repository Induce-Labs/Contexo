/** LinkedIn host + page-kind helpers for rich page saves. */

export type LinkedInPageKind = "post" | "profile" | "company" | "job" | "other";

const LINKEDIN_HOSTS = new Set(["linkedin.com", "www.linkedin.com"]);

export function isLinkedInHost(hostname: string): boolean {
  const host = hostname.toLowerCase();
  return LINKEDIN_HOSTS.has(host) || host.endsWith(".linkedin.com");
}

export function isLinkedInTabUrl(url: string | undefined): boolean {
  if (!url) {
    return false;
  }
  try {
    return isLinkedInHost(new URL(url).hostname);
  } catch {
    return false;
  }
}

export function detectLinkedInPageKind(href: string): LinkedInPageKind {
  let parsed: URL;
  try {
    parsed = new URL(href);
  } catch {
    return "other";
  }
  if (!isLinkedInHost(parsed.hostname)) {
    return "other";
  }
  const path = parsed.pathname;
  if (
    path.includes("/feed/update/") ||
    path.includes("/posts/") ||
    path.includes("/pulse/") ||
    /\/activity-\d+/.test(path)
  ) {
    return "post";
  }
  if (path.startsWith("/in/")) {
    return "profile";
  }
  if (path.startsWith("/company/") || path.startsWith("/school/")) {
    return "company";
  }
  if (path.startsWith("/jobs/view/") || path.startsWith("/jobs/collections/")) {
    return "job";
  }
  return "other";
}

/** Profile slug from /in/{slug}/ (or trailing path segments under /in/). */
export function linkedInProfileSlug(href: string): string | null {
  let parsed: URL;
  try {
    parsed = new URL(href);
  } catch {
    return null;
  }
  if (!isLinkedInHost(parsed.hostname)) {
    return null;
  }
  const match = parsed.pathname.match(/^\/in\/([A-Za-z0-9_-]+)/i);
  return match?.[1] ?? null;
}

/** Canonical public profile URL. */
export function normalizeLinkedInProfileUrl(href: string): string | null {
  const slug = linkedInProfileSlug(href);
  if (!slug) {
    return null;
  }
  return `https://www.linkedin.com/in/${slug}/`;
}

export function canonicalLinkedInProfileUrl(href: string): string | null {
  return normalizeLinkedInProfileUrl(href);
}

/** True for LinkedIn CDN profile/media image hosts. */
export function isLinkedInCdnImageUrl(value: string | null | undefined): value is string {
  if (typeof value !== "string" || !(value.startsWith("http://") || value.startsWith("https://"))) {
    return false;
  }
  try {
    const host = new URL(value).hostname.toLowerCase();
    return host === "media.licdn.com" || host.endsWith(".licdn.com") || host.endsWith(".linkedin.com");
  } catch {
    return false;
  }
}
