import type { ItemResponse } from "@/lib/api";
import { getTextBody } from "@/lib/item-fields";

import { StackCard } from "../StackCard";

const DATE = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", year: "2-digit" });

/** A note: its text fading out over grey sheets. Notion pages sit on butter-coloured ones. */
export function TextCard({
  item,
  onOpen,
}: {
  item: ItemResponse;
  onOpen: (item: ItemResponse) => void;
}) {
  const body = getTextBody(item);
  const isNotion = item.source_domain === "notion.so";
  // Butter = a top-level Notion page (holds subpages); periwinkle = a subpage that lives inside another page.
  const isSubpage = isNotion && Boolean(item.notion_subpage);
  const title = item.title?.trim() || (body ? body.split("\n")[0].slice(0, 80) : "Text");
  const created = new Date(item.created_at);
  const date = Number.isNaN(created.getTime()) ? "" : DATE.format(created);
  return (
    <StackCard
      tone={isNotion ? "notion" : "texts"}
      onOpen={() => onOpen(item)}
      title={title}
      detail={[isSubpage ? "Notion subpage" : isNotion ? "Notion" : "Text", date].filter(Boolean).join(" · ")}
      preview={<span className="cx-fade block h-full overflow-hidden whitespace-pre-wrap break-words px-2.5 py-2 text-xs leading-relaxed text-foreground/70">{body || title}</span>}
    />
  );
}
