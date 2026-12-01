import type { ItemResponse } from "@/lib/api";

import { itemFormatBadge } from "../item-format-badge";
import { CardCaption } from "../shared/CardCaption";
import { LinkMediaFrame } from "../shared/LinkMediaFrame";

export function PdfCard({
  item,
  onOpen,
}: {
  item: ItemResponse;
  onOpen: (item: ItemResponse) => void;
}) {
  return (
    <li className="flex h-full min-w-0 list-none flex-col">
      <button
        type="button"
        onClick={() => onOpen(item)}
        className="relative flex h-full w-full min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-surface text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
      >
        <LinkMediaFrame
          src={null}
          alt={item.title || "PDF"}
          badge={itemFormatBadge(item)}
          fallback={item.title || "PDF"}
        />
        <CardCaption>{item.title || item.source_domain || "Untitled PDF"}</CardCaption>
      </button>
    </li>
  );
}
