import type { ItemResponse } from "@/lib/api";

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
    <li className="min-w-0">
      <button
        type="button"
        onClick={() => onOpen(item)}
        className="flex w-full flex-col overflow-hidden rounded-xl border border-border bg-surface text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
      >
        <LinkMediaFrame src={youtube.thumbnail} alt={youtube.title} fallback="YouTube" />
        <p className="line-clamp-2 break-words px-3 py-2 text-sm font-semibold text-foreground">
          {youtube.title}
        </p>
      </button>
    </li>
  );
}
