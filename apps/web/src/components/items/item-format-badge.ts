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
  if (youtubePreview(item)) {
    return "Video";
  }
  return "Link";
}
