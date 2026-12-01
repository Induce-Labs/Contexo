import type { ItemResponse } from "@/lib/api";

import { itemFormatBadge } from "../item-format-badge";
import { CardCaption } from "../shared/CardCaption";
import { LinkMediaFrame } from "../shared/LinkMediaFrame";
import { youtubePreview } from "./link-preview";

export function YouTubeCard({
  item,
  onOpen,
}: {
  item: ItemResponse;
  onOpen: (item: ItemResponse) => void;
}) {
  const youtube = youtubePreview(item);
  if (!youtube) {
    return null;
  }
  return (
    <li className="flex h-full min-w-0 list-none flex-col">
      <button
        type="button"
        onClick={() => onOpen(item)}
        className="flex h-full w-full min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-surface text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
      >
        <LinkMediaFrame
          src={youtube.thumbnail}
          alt={youtube.title}
          badge={itemFormatBadge(item)}
          fallback="YouTube"
        />
        <CardCaption>{youtube.title}</CardCaption>
      </button>
    </li>
  );
}
