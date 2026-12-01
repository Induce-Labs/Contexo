import { createSavedItem } from "../lib/api";

import { alreadySavedMessage, shortTitleFromText, type WithFreshToken } from "./helpers";

/** Save a page / profile / video URL as a Links item (optional preview URL in extracted_text). */
export async function saveLinkUrlItem(
  withFreshAccessToken: WithFreshToken,
  sourceUrl: string,
  title?: string,
  avatarUrl?: string,
  indexedText?: string,
): Promise<string> {
  if (!(sourceUrl.startsWith("http://") || sourceUrl.startsWith("https://"))) {
    throw new Error("Only http(s) URLs can be saved.");
  }
  const avatar =
    typeof avatarUrl === "string" &&
    (avatarUrl.startsWith("http://") || avatarUrl.startsWith("https://"))
      ? avatarUrl
      : undefined;
  const indexed =
    typeof indexedText === "string" && indexedText.trim().length >= 20
      ? indexedText.trim().slice(0, 8000)
      : undefined;
  try {
    await withFreshAccessToken((token) =>
      createSavedItem(token, {
        title: shortTitleFromText(title?.trim() || sourceUrl),
        source_url: sourceUrl,
        extracted_text: avatar ?? null,
        indexed_text: indexed ?? null,
        content_type_hint: "link",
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
