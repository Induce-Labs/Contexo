"use client";

import { useEffect, useState } from "react";

import { fetchItemImagePreview, type ItemResponse } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";
import { displayImageSrc, filenameFromUrl, formatImageBadgeFromUrl, getImageUrl } from "@/lib/item-fields";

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
    <li className="flex h-full min-w-0 list-none flex-col">
      <button
        type="button"
        onClick={() => onOpen(item)}
        className="group relative block aspect-[4/4.4] w-full overflow-hidden rounded-[22px] bg-accent-soft text-left shadow-[0_26px_40px_-26px_var(--fmt-images)] transition-transform duration-300 hover:-translate-y-0.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink focus-visible:ring-offset-2 focus-visible:ring-offset-background motion-reduce:transition-none motion-reduce:hover:translate-y-0"
      >
        {previewSrc ? (
          // eslint-disable-next-line @next/next/no-img-element -- Drive previews use an authenticated blob URL
          <img
            src={previewSrc}
            alt={item.title || "Saved image"}
            className="absolute inset-0 h-full w-full object-cover transition-transform duration-500 group-hover:scale-[1.03] motion-reduce:transition-none motion-reduce:group-hover:scale-100"
            loading="lazy"
            referrerPolicy="no-referrer"
          />
        ) : (
          <span className="absolute inset-0 grid place-items-center bg-[linear-gradient(160deg,var(--fmt-images),var(--accent-soft))]" aria-hidden>
            <svg viewBox="0 0 24 24" className="h-10 w-10 text-white/80" fill="none" stroke="currentColor" strokeWidth="1.6"><rect x="3" y="4" width="18" height="16" rx="3" /><circle cx="9" cy="10" r="2" /><path d="m21 16-5-5-8 8" /></svg>
          </span>
        )}
        {/* Frosted fade: the photo blurs and darkens toward the bottom so the text stays readable */}
        <span className="absolute inset-x-0 bottom-0 h-[55%] backdrop-blur-md [mask-image:linear-gradient(to_bottom,transparent,black_45%)]" aria-hidden />
        <span className="absolute inset-x-0 bottom-0 h-[60%] bg-gradient-to-b from-transparent to-[#120f24d9]" aria-hidden />
        <span className="absolute inset-x-0 bottom-0 grid gap-2.5 p-3.5">
          <span className="grid gap-0.5">
            <span className="line-clamp-2 break-words text-[15px] font-bold leading-snug text-white">{item.title || item.source_domain || "Untitled"}</span>
            <span className="text-[11px] font-medium text-white/75">{kind}{date ? ` · ${date}` : ""}</span>
          </span>
          <span className="mr-10 flex items-center justify-between rounded-xl border border-white/20 bg-white/15 px-3 py-2 text-xs font-semibold text-white backdrop-blur">
            Open
            <svg viewBox="0 0 24 24" className="h-3.5 w-3.5" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" aria-hidden><path d="m9 6 6 6-6 6" /></svg>
          </span>
        </span>
      </button>
    </li>
  );
}

export function imageDownloadUrl(item: ItemResponse): string | null {
  return getImageUrl(item) || item.source_url;
}

export { filenameFromUrl };
