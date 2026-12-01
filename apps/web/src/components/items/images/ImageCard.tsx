import type { ItemResponse } from "@/lib/api";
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
  if (!imageUrl) {
    return null;
  }

  return (
    <li className="flex h-full min-w-0 list-none flex-col">
      <button
        type="button"
        onClick={() => onOpen(item)}
        className="flex h-full w-full min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-surface text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
      >
        <div className="relative aspect-video w-full overflow-hidden bg-[#ececec]">
          <MediaBadge label={itemFormatBadge(item)} />
          {/* eslint-disable-next-line @next/next/no-img-element -- remote saved URLs */}
          <img
            src={displayImageSrc(imageUrl)}
            alt={item.title || "Saved image"}
            className="absolute inset-0 h-full w-full object-cover"
            loading="lazy"
            referrerPolicy="no-referrer"
          />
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
