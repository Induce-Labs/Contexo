"use client";

import { useEffect, useState } from "react";

import { fetchItemImagePreview, type ItemResponse } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";
import { displayImageSrc, filenameFromUrl, formatImageBadgeFromUrl, getImageUrl } from "@/lib/item-fields";

import { StackCard } from "../StackCard";

const SAVED_DATE = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short" });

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

  const titleExt = item.title?.match(/\.(png|jpe?g|gif|webp|avif|svg)$/i)?.[1];
  const kind = (imageUrl && formatImageBadgeFromUrl(imageUrl)) || (titleExt ? titleExt.replace(/jpeg/i, "jpg").toUpperCase() : "Image");
  const saved = new Date(item.created_at);
  const date = Number.isNaN(saved.getTime()) ? "" : SAVED_DATE.format(saved);

  return (
    <StackCard
      tone="images"
      onOpen={() => onOpen(item)}
      title={item.title || item.source_domain || "Untitled"}
      detail={`${kind}${date ? ` · ${date}` : ""}`}
      preview={previewSrc ? (
        // eslint-disable-next-line @next/next/no-img-element -- Drive previews use an authenticated blob URL
        <img
          src={previewSrc}
          alt={item.title || "Saved image"}
          className="h-full w-full object-cover"
          loading="lazy"
          referrerPolicy="no-referrer"
        />
      ) : (
        <span className="grid h-full place-items-center" aria-hidden>
          <svg viewBox="0 0 24 24" className="h-9 w-9 text-muted" fill="none" stroke="currentColor" strokeWidth="1.6"><rect x="3" y="4" width="18" height="16" rx="3" /><circle cx="9" cy="10" r="2" /><path d="m21 16-5-5-8 8" /></svg>
        </span>
      )}
    />
  );
}

export function imageDownloadUrl(item: ItemResponse): string | null {
  return getImageUrl(item) || item.source_url;
}

export { filenameFromUrl };
