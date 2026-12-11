/** Pinterest URL helpers for feed image right-click. */

function hostnameLooksLikePinterest(hostname: string): boolean {
  const host = hostname.toLowerCase();
  if (host === "pinterest.com" || host.endsWith(".pinterest.com")) {
    return true;
  }
  // Country TLDs: pinterest.co.uk, pinterest.fr, www.pinterest.de, …
  return /(^|\.)pinterest\.[a-z.]+$/i.test(host);
}

export function isPinterestHost(hostname: string): boolean {
  return hostnameLooksLikePinterest(hostname);
}

export function isPinterestTabUrl(url: string | undefined): boolean {
  if (!url) {
    return false;
  }
  try {
    return isPinterestHost(new URL(url).hostname);
  } catch {
    return false;
  }
}

export function isPinterestCdnImageUrl(url: string): boolean {
  try {
    const host = new URL(url).hostname.toLowerCase();
    return host === "i.pinimg.com" || host.endsWith(".pinimg.com");
  } catch {
    return false;
  }
}

/** Prefer closeup-sized pin files over feed thumbs (`/236x/`, `/474x/`). */
export function preferPinterestCloseupUrl(url: string): string {
  if (!isPinterestCdnImageUrl(url)) {
    return url;
  }
  return url.replace(/\/(236x|474x)\//i, "/736x/");
}
