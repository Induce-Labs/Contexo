import type { ItemResponse } from "@/lib/api";

import { itemFormatBadge } from "../item-format-badge";
import { CardCaption } from "../shared/CardCaption";
import { MediaBadge } from "../shared/MediaBadge";
import { xProfilePreview } from "./link-preview";

export function XCard({
  item,
  onOpen,
  enrichedPhoto,
}: {
  item: ItemResponse;
  onOpen: (item: ItemResponse) => void;
  enrichedPhoto?: string | null;
}) {
  const profile = xProfilePreview(item);
  if (!profile) {
    return null;
  }
  const photo = profile.photo || enrichedPhoto || null;
  const savedTitle = item.title?.trim() ?? "";
  const label = savedTitle && savedTitle !== profile.username ? savedTitle : profile.username;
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
            // eslint-disable-next-line @next/next/no-img-element -- X profile photo from pbs.twimg.com
            <img
              src={photo}
              alt={label}
              className="absolute inset-0 h-full w-full object-cover"
              loading="lazy"
              referrerPolicy="no-referrer"
            />
          ) : (
            <div className="absolute inset-0 flex items-center justify-center text-2xl font-semibold text-foreground">
              {label.replace(/^@/, "").slice(0, 1).toUpperCase()}
            </div>
          )}
        </div>
        <CardCaption>{label}</CardCaption>
      </button>
    </li>
  );
}
