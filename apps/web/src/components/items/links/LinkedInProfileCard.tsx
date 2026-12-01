import type { ItemResponse } from "@/lib/api";
import { displayImageSrc, getLinkThumbnail } from "@/lib/item-fields";

import { itemFormatBadge } from "../item-format-badge";
import { MediaBadge } from "../shared/MediaBadge";
import { linkedInProfileFromItem, looksLikeLinkedInProfilePic } from "./link-preview";

export function LinkedInProfileCard({
  item,
  onOpen,
  enrichedPhoto,
}: {
  item: ItemResponse;
  onOpen: (item: ItemResponse) => void;
  enrichedPhoto?: string | null;
}) {
  const profile = linkedInProfileFromItem(item);
  if (!profile) {
    return null;
  }
  const stored = getLinkThumbnail(item);
  const storedOk = stored && looksLikeLinkedInProfilePic(stored) ? stored : null;
  const photo = enrichedPhoto || storedOk || profile.photo || null;
  const handle = `@${profile.slug}`;
  const savedTitle = item.title?.trim() ?? "";
  const name = savedTitle && savedTitle !== profile.name ? savedTitle : profile.name;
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
            // eslint-disable-next-line @next/next/no-img-element -- LinkedIn profile photo, proxied when CDN
            <img
              src={displayImageSrc(photo)}
              alt={name}
              className="absolute inset-0 h-full w-full object-cover"
              loading="lazy"
              referrerPolicy="no-referrer"
            />
          ) : (
            <div className="absolute inset-0 flex items-center justify-center text-2xl font-semibold text-foreground">
              {name.slice(0, 1).toUpperCase()}
            </div>
          )}
        </div>
        <div className="flex min-h-14 flex-1 flex-col justify-center px-3 py-2">
          <p className="break-words text-sm font-semibold leading-5 text-foreground">{name}</p>
          <p className="break-words text-xs text-muted">{handle}</p>
        </div>
      </button>
    </li>
  );
}
