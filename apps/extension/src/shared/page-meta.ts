const PAGE_TEXT_LIMIT = 8000;

/** Visible page text for search indexing. Empty and very short pages return null. */
export function readPageTextExcerpt(doc: Document = document): string | null {
  const raw = doc.body?.innerText ?? "";
  const text = raw.replace(/\s+/g, " ").trim();
  if (text.length < 20) {
    return null;
  }
  return text.slice(0, PAGE_TEXT_LIMIT);
}

/** Shared helpers for page Open Graph / preview enrichment. */

export type PagePreview = {
  title: string | null;
  previewImageUrl: string | null;
};

export function isHttpUrl(value: string | null | undefined): value is string {
  return typeof value === "string" && (value.startsWith("http://") || value.startsWith("https://"));
}

export function metaContent(doc: Document, selectors: string[]): string | null {
  for (const selector of selectors) {
    const el = doc.querySelector(selector);
    const content = el?.getAttribute("content")?.trim();
    if (content) {
      return content;
    }
  }
  return null;
}

/** Read og/twitter title + image from the open document. */
export function readOpenGraphPreview(doc: Document = document): PagePreview {
  const rawTitle = metaContent(doc, [
    'meta[property="og:title"]',
    'meta[name="twitter:title"]',
  ]);
  const rawImage = metaContent(doc, [
    'meta[property="og:image"]',
    'meta[property="og:image:url"]',
    'meta[name="twitter:image"]',
    'meta[name="twitter:image:src"]',
  ]);

  let previewImageUrl: string | null = null;
  if (rawImage) {
    try {
      const absolute = new URL(rawImage, doc.location?.href ?? undefined).toString();
      previewImageUrl = isHttpUrl(absolute) ? absolute : null;
    } catch {
      previewImageUrl = null;
    }
  }

  const title = rawTitle?.replace(/\s+/g, " ").trim() || null;
  return { title, previewImageUrl };
}

/**
 * Best site icon from the document (apple-touch-icon, then largest rel=icon).
 * Returns an absolute http(s) URL, or null.
 */
export function readSiteIcon(doc: Document = document): string | null {
  const links = Array.from(doc.querySelectorAll("link[rel][href]"));
  let bestHref: string | null = null;
  let bestScore = -1;
  for (const el of links) {
    const rel = (el.getAttribute("rel") || "").toLowerCase();
    if (rel.includes("mask-icon")) {
      continue;
    }
    const tokens = rel.split(/\s+/);
    const isIcon =
      tokens.includes("icon") ||
      tokens.includes("apple-touch-icon") ||
      tokens.includes("apple-touch-icon-precomposed");
    if (!isIcon) {
      continue;
    }
    const href = el.getAttribute("href")?.trim();
    if (!href) {
      continue;
    }
    let absolute: string;
    try {
      absolute = new URL(href, doc.location?.href ?? undefined).toString();
    } catch {
      continue;
    }
    if (!isHttpUrl(absolute)) {
      continue;
    }
    const sizes = el.getAttribute("sizes") || "";
    const parsed = sizes
      .split(/\s+/)
      .map((part) => Number.parseInt(part, 10))
      .filter((size) => Number.isFinite(size) && size > 0);
    const size = parsed.length > 0 ? Math.max(...parsed) : 0;
    let score = size;
    if (rel.includes("apple-touch-icon")) {
      score += 180;
    }
    const type = (el.getAttribute("type") || "").toLowerCase();
    if (type.includes("svg") || absolute.toLowerCase().endsWith(".svg")) {
      score += 1000;
    }
    if (score > bestScore) {
      bestScore = score;
      bestHref = absolute;
    }
  }
  return bestHref;
}
