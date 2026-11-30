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
