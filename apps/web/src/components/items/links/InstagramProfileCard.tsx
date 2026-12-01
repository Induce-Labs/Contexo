import type { ItemResponse } from "@/lib/api";
import { displayImageSrc, getLinkThumbnail } from "@/lib/item-fields";

import { instagramProfileHandleFromItem } from "./link-preview";

export function InstagramProfileCard({
  item,
  onOpen,
  enrichedPhoto,
  onPhotoError,
}: {
  item: ItemResponse;
  onOpen: (item: ItemResponse) => void;
  enrichedPhoto?: string | null;
  onPhotoError?: () => void;
}) {
  const igHandle = instagramProfileHandleFromItem(item);
  if (!igHandle) {
    return null;
  }
  const stored = getLinkThumbnail(item);
  // Saved header photo wins. The public-page lookup is only a fill-in when nothing was stored.
  const photo = stored || enrichedPhoto || null;
  const savedTitle = item.title?.trim() ?? "";
  const savedHandle = savedTitle.match(/^@([A-Za-z0-9._]{1,30})$/)?.[1];
  const automatic = `@${savedHandle || igHandle}`;
  const username = savedTitle && savedTitle !== automatic ? savedTitle : automatic;
  return (
    <li className="min-w-0">
      <button
        type="button"
        onClick={() => onOpen(item)}
        className="flex w-full flex-col overflow-hidden rounded-xl border border-border bg-surface p-3 text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
      >
        <div className="relative aspect-square w-full overflow-hidden rounded-xl bg-[#ececec]">
          {photo ? (
            // eslint-disable-next-line @next/next/no-img-element -- Instagram profile photo, proxied when CDN
            <img
              src={displayImageSrc(photo)}
              alt={username}
              className="absolute inset-0 h-full w-full object-cover"
              loading="lazy"
              referrerPolicy="no-referrer"
              onError={() => onPhotoError?.()}
            />
          ) : (
            <div className="absolute inset-0 flex items-center justify-center text-2xl font-semibold text-foreground">
              {igHandle.slice(0, 1).toUpperCase()}
            </div>
          )}
        </div>
        <p className="mt-2 truncate text-sm font-semibold text-foreground">{username}</p>
      </button>
    </li>
  );
}
