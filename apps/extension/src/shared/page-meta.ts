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
