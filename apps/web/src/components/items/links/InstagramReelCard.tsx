import type { ItemResponse } from "@/lib/api";

import { LinkMediaFrame } from "../shared/LinkMediaFrame";
import { instagramReelCover, instagramReelTitle } from "./link-preview";

export function InstagramReelCard({
  item,
  onOpen,
  caption,
  enrichedCover,
  coverBroken,
  onCoverError,
}: {
  item: ItemResponse;
  onOpen: (item: ItemResponse) => void;
  caption?: string | null;
  enrichedCover?: string | null;
  coverBroken?: boolean;
  onCoverError?: () => void;
}) {
  const baseTitle = instagramReelTitle(item);
  if (!baseTitle) {
    return null;
  }
  const reelCaption = caption || baseTitle;
  const cover = coverBroken ? null : enrichedCover || instagramReelCover(item);
  return (
    <li className="min-w-0">
      <button
        type="button"
        onClick={() => onOpen(item)}
        className="flex w-full flex-col overflow-hidden rounded-xl border border-border bg-surface text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
      >
        <LinkMediaFrame
          src={cover}
          alt={reelCaption}
          badge="Reel"
          fallback="Reel"
          onError={cover ? onCoverError : undefined}
        />
        <p className="line-clamp-3 break-words px-3 py-2 text-sm font-semibold text-foreground">
          {reelCaption}
        </p>
      </button>
    </li>
  );
}
