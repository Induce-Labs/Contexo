"use client";

import type { ItemResponse } from "@/lib/api";

import { ImageCard } from "./images/ImageCard";
import { LinkCard } from "./links/LinkCard";
import { PdfCard } from "./pdfs/PdfCard";
import { TextCard } from "./texts/TextCard";

export type ItemCardEnrichment = {
  reelCaptions: Record<string, string>;
  reelCovers: Record<string, string>;
  profilePhotos: Record<string, string>;
  linkedInPhotos: Record<string, string>;
  xAvatars: Record<string, string>;
  brokenCovers: Record<string, true>;
  markCoverBroken: (itemId: string) => void;
  markProfileThumbBad: (itemId: string) => void;
};

/**
 * Dispatches by content_type first, then (for links) by platform shape.
 * Category-specific cards live under items/{links,images,texts,pdfs}/.
 */
export function ItemCardRouter({
  item,
  onOpen,
  enrichment,
}: {
  item: ItemResponse;
  onOpen: (item: ItemResponse) => void;
  enrichment: ItemCardEnrichment;
}) {
  if (item.content_type === "image") {
    return <ImageCard item={item} onOpen={onOpen} />;
  }

  if (item.content_type === "text") {
    return <TextCard item={item} onOpen={onOpen} />;
  }

  if (item.content_type === "pdf" || item.content_type === "file") {
    return <PdfCard item={item} onOpen={onOpen} />;
  }

  // Links (and unknown → treat as a link)
  return <LinkCard item={item} onOpen={onOpen} reelCaption={enrichment.reelCaptions[item.id]} />;
}
