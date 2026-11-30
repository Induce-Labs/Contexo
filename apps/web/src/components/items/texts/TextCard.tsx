import type { ItemResponse } from "@/lib/api";
import { getTextBody } from "@/lib/item-fields";

export function TextCard({
  item,
  onOpen,
}: {
  item: ItemResponse;
  onOpen: (item: ItemResponse) => void;
}) {
  const fullText = getTextBody(item);
  return (
    <li className="min-w-0">
      <button
        type="button"
        onClick={() => onOpen(item)}
        className="relative flex w-full flex-col overflow-hidden rounded-xl border border-border bg-surface text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
      >
        {fullText ? (
          <div className="flex aspect-video w-full flex-col justify-between overflow-hidden bg-[#ececec] p-3">
            <p className="line-clamp-4 whitespace-pre-wrap break-words text-sm leading-relaxed text-foreground">
              {fullText}
            </p>
          </div>
        ) : (
          <div className="flex aspect-video w-full items-center justify-center bg-[#ececec] px-3 text-sm font-semibold text-foreground">
            Text
          </div>
        )}
        <p className="line-clamp-2 break-words px-3 py-2 text-sm font-semibold text-foreground">
          {item.title || "Text"}
        </p>
      </button>
    </li>
  );
}
