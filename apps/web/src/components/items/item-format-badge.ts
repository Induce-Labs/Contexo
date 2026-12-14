import type { ItemResponse } from "@/lib/api";

import {
  instagramMediaBadge,
  instagramProfileHandleFromItem,
  linkedInProfileFromItem,
  xProfilePreview,
  youtubePreview,
} from "./links/link-preview";

export type ItemFormatBadge =
  | "Reel"
  | "Post"
  | "Tweet"
  | "Article"
  | "Company"
  | "Profile"
  | "Video"
  | "Link"
  | "Image"
  | "Text"
  | "PDF"
  | "File";

/** Top-left format pill for item cards (Reel, Profile, Image, …). */
export function itemFormatBadge(item: ItemResponse): ItemFormatBadge {
  if (item.content_type === "image") {
    return "Image";
  }
  if (item.content_type === "text") {
    return "Text";
  }
  if (item.content_type === "pdf") {
    return "PDF";
  }
  if (item.content_type === "file") return "File";

  const ig = instagramMediaBadge(item);
  if (ig === "Reel" || ig === "Post") {
    return ig;
  }
  if (instagramProfileHandleFromItem(item) || linkedInProfileFromItem(item) || xProfilePreview(item)) {
    return "Profile";
  }
  if (item.content_type === "link" && item.source_url) {
    try {
      const path = new URL(item.source_url).pathname;
      if (item.source_section === "x" && /\/[A-Za-z0-9_]+\/status\/\d+/i.test(path)) {
        return "Tweet";
      }
      if (item.source_section === "linkedin") {
        if (/^\/pulse\//i.test(path)) return "Article";
        if (/^\/(?:company|school)\//i.test(path)) return "Company";
        if (/^\/posts\//i.test(path) || /^\/feed\/update\//i.test(path)) return "Post";
      }
    } catch {
      // Fall through to a regular Link badge when a saved URL is malformed.
    }
  }
  if (youtubePreview(item)) {
    return "Video";
  }
  return "Link";
}
