import type { ItemResponse } from "@/lib/api";
import { displayImageSrc, getLinkThumbnail } from "@/lib/item-fields";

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
    <li className="min-w-0">
      <button
        type="button"
        onClick={() => onOpen(item)}
        className="flex w-full flex-col overflow-hidden rounded-xl border border-border bg-surface p-3 text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
      >
        <div className="relative aspect-square w-full overflow-hidden rounded-xl bg-[#ececec]">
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
        <p className="mt-2 truncate text-sm font-semibold text-foreground">{name}</p>
        <p className="truncate text-xs text-muted">{handle}</p>
      </button>
    </li>
  );
}
