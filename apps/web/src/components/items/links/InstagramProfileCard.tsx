import type { ItemResponse } from "@/lib/api";
import { displayImageSrc, getLinkThumbnail } from "@/lib/item-fields";

import { itemFormatBadge } from "../item-format-badge";
import { CardCaption } from "../shared/CardCaption";
import { MediaBadge } from "../shared/MediaBadge";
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
    <li className="flex h-full min-w-0 list-none flex-col">
      <button
        type="button"
        onClick={() => onOpen(item)}
        className="flex h-full w-full min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-surface text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
      >
        <div className="relative aspect-video w-full overflow-hidden bg-[#ececec]">
          <MediaBadge label={itemFormatBadge(item)} />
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
        <CardCaption>{username}</CardCaption>
      </button>
    </li>
  );
}
