import { createSavedItem } from "../lib/api";
import { normalizeInstagramPostUrl } from "../shared/instagram";

import { alreadySavedMessage, titleFromImageUrl, type WithFreshToken } from "./helpers";

function isHttpUrl(value: string): boolean {
  return value.startsWith("http://") || value.startsWith("https://");
}

function instagramPostTitle(raw: string | null | undefined): string {
  const text = raw?.replace(/\s+/g, " ").trim() ?? "";
  const quoted = text.match(/on Instagram:\s*"([^"]+)"/i);
  if (quoted?.[1]) {
    const caption = quoted[1].trim();
    return caption.length > 80 ? `${caption.slice(0, 77)}...` : caption;
  }
  if (!text || /^instagram$/i.test(text) || /instagram photos/i.test(text) || /^photo by /i.test(text)) {
    return "Post";
  }
  return text.length > 80 ? `${text.slice(0, 77)}...` : text;
}

/** Save a remote image URL as an Images item. */
export async function saveImageFromSrcUrlItem(
  withFreshAccessToken: WithFreshToken,
  srcUrl: string,
  pageTitle?: string,
): Promise<string> {
  if (!isHttpUrl(srcUrl)) {
    throw new Error("Only http(s) image URLs can be saved. Data or blob images are not supported.");
  }
  try {
    await withFreshAccessToken((token) =>
      createSavedItem(token, {
        title: titleFromImageUrl(srcUrl, pageTitle),
        source_url: srcUrl,
        content_type_hint: "image",
      }),
    );
  } catch (error) {
    const already = alreadySavedMessage(error);
    if (already) {
      return already;
    }
    throw error;
  }
  return "Added to Contexo";
}

/** Save an Instagram photo post as an Images item (optional CDN preview in extracted_text). */
export async function saveInstagramPostItem(
  withFreshAccessToken: WithFreshToken,
  postUrl: string,
  imageUrl: string | null,
  title: string,
): Promise<string> {
  const preview =
    imageUrl && isHttpUrl(imageUrl) && !normalizeInstagramPostUrl(imageUrl) && imageUrl.length <= 7000
      ? imageUrl
      : null;
  try {
    await withFreshAccessToken((token) =>
      createSavedItem(token, {
        title: instagramPostTitle(title),
        source_url: normalizeInstagramPostUrl(postUrl) || postUrl,
        extracted_text: preview,
        content_type_hint: "image",
      }),
    );
  } catch (error) {
    const already = alreadySavedMessage(error);
    if (already) {
      return already;
    }
    throw error;
  }
  return "Added to Contexo";
}
