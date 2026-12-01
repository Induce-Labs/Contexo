import type { ItemResponse } from "@/lib/api";

import { CardCaption } from "../shared/CardCaption";
import { LinkMediaFrame } from "../shared/LinkMediaFrame";
import { itemFormatBadge } from "../item-format-badge";
import { displayedReelCaption, instagramReelCover, instagramReelTitle } from "./link-preview";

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
  if (!instagramReelTitle(item)) {
    return null;
  }
  const reelCaption = displayedReelCaption(item, caption) || "Reel";
  const cover = coverBroken ? null : enrichedCover || instagramReelCover(item);
  return (
    <li className="flex h-full min-w-0 list-none flex-col">
      <button
        type="button"
        onClick={() => onOpen(item)}
        className="flex h-full w-full min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-surface text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
      >
        <LinkMediaFrame
          src={cover}
          alt={reelCaption}
          badge={itemFormatBadge(item)}
          fallback="Reel"
          onError={cover ? onCoverError : undefined}
        />
        <CardCaption>{reelCaption}</CardCaption>
      </button>
    </li>
  );
}
