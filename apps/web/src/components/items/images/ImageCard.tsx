"use client";

import { useEffect, useState } from "react";

import { fetchItemImagePreview, type ItemResponse } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";
import { displayImageSrc, filenameFromUrl, getImageUrl } from "@/lib/item-fields";

import { itemFormatBadge } from "../item-format-badge";
import { CardCaption } from "../shared/CardCaption";
import { MediaBadge } from "../shared/MediaBadge";

export function ImageCard({
  item,
  onOpen,
}: {
  item: ItemResponse;
  onOpen: (item: ItemResponse) => void;
}) {
  const imageUrl = getImageUrl(item);
  const isGoogleDriveImage = Boolean(item.source_url?.includes("drive.google.com")) || !imageUrl;
  const [drivePreview, setDrivePreview] = useState<{ itemId: string; url: string } | null>(null);

  useEffect(() => {
    if (!isGoogleDriveImage) {
      return;
    }

    let cancelled = false;
    let objectUrl: string | null = null;
    async function loadPreview() {
      try {
        const token = await getAccessJwt();
        const blob = await fetchItemImagePreview(token, item.id);
        objectUrl = URL.createObjectURL(blob);
        if (!cancelled) setDrivePreview({ itemId: item.id, url: objectUrl });
        else URL.revokeObjectURL(objectUrl);
      } catch {
        // Leave the media area as a neutral placeholder when Drive cannot preview it.
      }
    }
    void loadPreview();
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [isGoogleDriveImage, item.id]);

  const previewSrc = isGoogleDriveImage
    ? drivePreview?.itemId === item.id ? drivePreview.url : null
    : imageUrl ? displayImageSrc(imageUrl) : null;

  return (
    <li className="flex h-full min-w-0 list-none flex-col">
      <button
        type="button"
        onClick={() => onOpen(item)}
        className="flex h-full w-full min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-surface text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
      >
        <div className="relative aspect-video w-full overflow-hidden bg-[#ececec]">
          <MediaBadge label={itemFormatBadge(item)} />
          {previewSrc ? (
            // eslint-disable-next-line @next/next/no-img-element -- Drive previews use an authenticated blob URL
            <img
              src={previewSrc}
              alt={item.title || "Saved image"}
              className="absolute inset-0 h-full w-full object-cover"
              loading="lazy"
              referrerPolicy="no-referrer"
            />
          ) : null}
        </div>
        <CardCaption>{item.title || item.source_domain || "Untitled"}</CardCaption>
      </button>
    </li>
  );
}

export function imageDownloadUrl(item: ItemResponse): string | null {
  return getImageUrl(item) || item.source_url;
}

export { filenameFromUrl };
