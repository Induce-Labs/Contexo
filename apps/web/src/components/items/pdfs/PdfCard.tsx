import type { ItemResponse } from "@/lib/api";

import { LinkMediaFrame } from "../shared/LinkMediaFrame";

export function PdfCard({
  item,
  onOpen,
}: {
  item: ItemResponse;
  onOpen: (item: ItemResponse) => void;
}) {
  return (
    <li className="min-w-0">
      <button
        type="button"
        onClick={() => onOpen(item)}
        className="relative flex w-full flex-col overflow-hidden rounded-xl border border-border bg-surface text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
      >
        <LinkMediaFrame
          src={null}
          alt={item.title || "PDF"}
          badge="PDF"
          fallback={item.title || "PDF"}
        />
        <p className="line-clamp-2 break-words px-3 py-2 text-sm font-semibold text-foreground">
          {item.title || item.source_domain || "Untitled PDF"}
        </p>
      </button>
    </li>
  );
}
