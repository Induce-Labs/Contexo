import type { ItemResponse } from "@/lib/api";
import { getTextBody } from "@/lib/item-fields";

import { itemFormatBadge } from "../item-format-badge";
import { CardCaption } from "../shared/CardCaption";
import { MediaBadge } from "../shared/MediaBadge";

export function TextCard({
  item,
  onOpen,
}: {
  item: ItemResponse;
  onOpen: (item: ItemResponse) => void;
}) {
  const fullText = getTextBody(item);
  return (
    <li className="flex h-full min-w-0 list-none flex-col">
      <button
        type="button"
        onClick={() => onOpen(item)}
        className="relative flex h-full w-full min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-surface text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
      >
        {fullText ? (
          <div className="relative flex aspect-video w-full flex-col overflow-hidden bg-[#ececec] px-3 pb-3 pt-8">
            <MediaBadge label={itemFormatBadge(item)} />
            <p className="line-clamp-4 whitespace-pre-wrap break-words text-sm leading-relaxed text-neutral-900">
              {fullText}
            </p>
          </div>
        ) : (
          <div className="relative flex aspect-video w-full items-center justify-center bg-[#ececec] px-3 text-sm font-semibold text-neutral-900">
            <MediaBadge label={itemFormatBadge(item)} />
            Text
          </div>
        )}
        <CardCaption>{item.title || "Text"}</CardCaption>
      </button>
    </li>
  );
}
