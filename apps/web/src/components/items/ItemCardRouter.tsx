"use client";

import type { ItemResponse } from "@/lib/api";

import { ImageCard } from "./images/ImageCard";
import { GenericLinkCard } from "./links/GenericLinkCard";
import { InstagramProfileCard } from "./links/InstagramProfileCard";
import { InstagramReelCard } from "./links/InstagramReelCard";
import { LinkedInProfileCard } from "./links/LinkedInProfileCard";
import {
  instagramProfileHandleFromItem,
  instagramReelTitle,
  linkedInProfileFromItem,
  xProfilePreview,
  youtubePreview,
} from "./links/link-preview";
import { XCard } from "./links/XCard";
import { YouTubeCard } from "./links/YouTubeCard";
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
  downloadingId: string | null;
  onDownloadImage: (item: ItemResponse) => void;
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
    return (
      <ImageCard
        item={item}
        onOpen={onOpen}
        downloading={enrichment.downloadingId === item.id}
        onDownload={enrichment.onDownloadImage}
      />
    );
  }

  if (item.content_type === "text") {
    return <TextCard item={item} onOpen={onOpen} />;
  }

  if (item.content_type === "pdf") {
    return <PdfCard item={item} onOpen={onOpen} />;
  }

  // Links (and unknown → treat as generic link)
  if (instagramReelTitle(item)) {
    return (
      <InstagramReelCard
        item={item}
        onOpen={onOpen}
        caption={enrichment.reelCaptions[item.id]}
        enrichedCover={enrichment.reelCovers[item.id]}
        coverBroken={Boolean(enrichment.brokenCovers[item.id])}
        onCoverError={() => enrichment.markCoverBroken(item.id)}
      />
    );
  }

  if (instagramProfileHandleFromItem(item)) {
    return (
      <InstagramProfileCard
        item={item}
        onOpen={onOpen}
        enrichedPhoto={enrichment.profilePhotos[item.id]}
        onPhotoError={() => enrichment.markProfileThumbBad(item.id)}
      />
    );
  }

  if (linkedInProfileFromItem(item)) {
    return (
      <LinkedInProfileCard
        item={item}
        onOpen={onOpen}
        enrichedPhoto={enrichment.linkedInPhotos[item.id]}
      />
    );
  }

  if (youtubePreview(item)) {
    return <YouTubeCard item={item} onOpen={onOpen} />;
  }

  if (xProfilePreview(item)) {
    return (
      <XCard item={item} onOpen={onOpen} enrichedPhoto={enrichment.xAvatars[item.id]} />
    );
  }

  return <GenericLinkCard item={item} onOpen={onOpen} />;
}
