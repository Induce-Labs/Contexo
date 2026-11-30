import { createSavedItem } from "../lib/api";

import { alreadySavedMessage, shortTitleFromText, type WithFreshToken } from "./helpers";

/** Save a page selection as a Texts item. */
export async function saveSelectionTextItem(
  withFreshAccessToken: WithFreshToken,
  payload: {
    selectedText: string;
    sourceUrl?: string | null;
  },
): Promise<string> {
  const trimmed = payload.selectedText.trim();
  if (!trimmed) {
    throw new Error("Select text on the page first, then save the selection.");
  }
  try {
    await withFreshAccessToken((token) =>
      createSavedItem(token, {
        title: shortTitleFromText(trimmed),
        source_url: payload.sourceUrl ?? null,
        extracted_text: trimmed,
        content_type_hint: "text",
        has_selected_text: true,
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

/** Save tweet / status body as Texts. */
export async function saveTweetTextItem(
  withFreshAccessToken: WithFreshToken,
  sourceUrl: string,
  extractedText: string,
  title?: string,
): Promise<string> {
  if (!(sourceUrl.startsWith("http://") || sourceUrl.startsWith("https://"))) {
    throw new Error("Only http(s) URLs can be saved.");
  }
  const text = extractedText.trim();
  if (!text) {
    throw new Error("This tweet has no text to save.");
  }
  try {
    await withFreshAccessToken((token) =>
      createSavedItem(token, {
        title: title?.trim() || text.slice(0, 80),
        source_url: sourceUrl,
        extracted_text: text,
        content_type_hint: "text",
        has_selected_text: true,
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
