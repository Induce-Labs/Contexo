import type { ItemResponse } from "@/lib/api";
import { getTextBody } from "@/lib/item-fields";

const DATE = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", year: "2-digit" });

/** Clean note: bold title, the text fading out, and the date. Notion pages wear Notion's butter colour. */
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
  return (
    <li className="flex h-full min-w-0 list-none flex-col">
      <button
        type="button"
        onClick={() => onOpen(item)}
        style={{ "--c": isSubpage ? "var(--fmt-subpage)" : isNotion ? "var(--fmt-notion)" : "var(--fmt-texts)" } as React.CSSProperties}
        className="cx-glow relative flex h-full w-full flex-col gap-1.5 overflow-hidden rounded-[22px] border border-border bg-surface px-4 pb-3.5 pt-4 text-left shadow-[0_22px_40px_-30px_var(--card-shadow)] transition-transform duration-300 hover:-translate-y-0.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink focus-visible:ring-offset-2 focus-visible:ring-offset-background motion-reduce:transition-none motion-reduce:hover:translate-y-0"
      >
        <span className="relative line-clamp-2 pr-8 font-display text-base font-bold leading-tight text-foreground">{title}</span>
        {body && body !== title ? (
          <span className="cx-fade relative max-h-20 overflow-hidden whitespace-pre-wrap break-words text-xs leading-relaxed text-foreground/70">{body}</span>
        ) : null}
        <span className="relative mt-auto flex items-center pt-1.5 pr-10 text-[10px] font-extrabold uppercase tracking-[0.06em] text-muted">
          <span className="truncate">
            {isSubpage ? "Notion subpage · " : isNotion ? "Notion · " : ""}
            {Number.isNaN(created.getTime()) ? "" : DATE.format(created)}
          </span>
        </span>
        <span
            className="absolute right-3.5 top-3.5 grid h-6 w-6 rotate-6 place-items-center rounded-[8px] font-display text-[10px] font-extrabold normal-case tracking-normal shadow-[0_6px_12px_-6px_var(--card-shadow)]"
            style={{ background: "var(--c)", color: "var(--sticker-fg)" }}
            aria-hidden
          >
            {isNotion ? "N" : "Aa"}
        </span>
      </button>
    </li>
  );
}
