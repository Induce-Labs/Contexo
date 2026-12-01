import type { ItemResponse } from "@/lib/api";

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
    <li className="min-w-0">
      <button
        type="button"
        onClick={() => onOpen(item)}
        className="flex w-full flex-col overflow-hidden rounded-xl border border-border bg-surface p-3 text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
      >
        <div className="relative aspect-square w-full overflow-hidden rounded-xl bg-[#ececec]">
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
        <p className="mt-2 truncate text-sm font-semibold text-foreground">{label}</p>
      </button>
    </li>
  );
}
