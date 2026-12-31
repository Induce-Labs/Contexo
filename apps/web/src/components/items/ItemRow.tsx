"use client";

import type { ItemResponse } from "@/lib/api";
import { getImageUrl, getTextBody, displayImageSrc } from "@/lib/item-fields";

import { LinkLogo, linkTitle, platformOf, shortAddress } from "./links/LinkCard";
import { itemFormatBadge } from "./item-format-badge";
import { fileKind, Glyph } from "./pdfs/PdfCard";

const SAVED_DATE = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short" });

/** The row every list shares: thumbnail, title and tag, one detail line, then Open and the actions menu. */
export const ROW_CLASS = "grid min-h-[76px] w-full grid-cols-[44px_minmax(0,1fr)_auto] items-center gap-3.5 rounded-xl border border-border bg-surface py-3.5 pl-3.5 pr-14 text-left transition-colors hover:border-foreground/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink focus-visible:ring-offset-2 focus-visible:ring-offset-background";
export function ItemRow({ item, onOpen, title: shownTitle, date: shownDate, onContextMenu, children }: {
  item: ItemResponse; onOpen: (item: ItemResponse) => void; title?: string; date?: string;
  onContextMenu?: React.MouseEventHandler;
  /** The actions menu and dialogs, placed inside the row's list item. */
  children?: React.ReactNode;
}) {
  const saved = new Date(item.created_at);
  const date = shownDate ?? (Number.isNaN(saved.getTime()) ? "" : SAVED_DATE.format(saved));
  let tag: string;
  let thumb: React.ReactNode;
  let title = item.title?.trim() || item.source_domain || "Untitled";
  let detail = "";

  if (item.content_type === "image") {
    const url = getImageUrl(item);
    thumb = url ? (
      // eslint-disable-next-line @next/next/no-img-element -- saved image URL
      <img src={displayImageSrc(url)} alt="" className="h-11 w-11 rounded-[10px] object-cover" loading="lazy" referrerPolicy="no-referrer" />
    ) : (
      <span className="grid h-11 w-11 place-items-center rounded-[10px] text-white" style={{ background: "var(--fmt-images)" }}>
        <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden><rect x="3" y="4" width="18" height="16" rx="3" /><circle cx="9" cy="10" r="2" /><path d="m21 16-5-5-8 8" /></svg>
      </span>
    );
    detail = "";
    tag = "Image";
  } else if (item.content_type === "text") {
    const notion = item.source_domain === "notion.so";
    thumb = (
      <span className="grid h-11 w-11 place-items-center rounded-[10px] font-display text-sm font-extrabold" style={{ background: notion ? "var(--fmt-notion)" : "var(--fmt-texts)", color: "var(--sticker-fg)" }}>
        {notion ? "N" : "Aa"}
      </span>
    );
    detail = getTextBody(item)?.replace(/\s+/g, " ").slice(0, 120) ?? "";
    tag = notion ? "Notion" : "Text";
  } else if (item.content_type === "pdf" || item.content_type === "file") {
    const kind = fileKind(item);
    thumb = (
      <span className="grid h-11 w-11 place-items-center rounded-[10px] text-white" style={{ background: kind.color }}>
        <span className="grid place-items-center gap-0.5 [&_svg]:h-4 [&_svg]:w-4"><Glyph kind={kind.glyph} /><b className="text-[8px] font-extrabold leading-none">{kind.label}</b></span>
      </span>
    );
    detail = kind.name;
    tag = kind.label;
  } else {
    thumb = <LinkLogo item={item} platform={platformOf(item)} size="h-11 w-11" />;
    title = linkTitle(item, undefined);
    detail = shortAddress(item);
    tag = itemFormatBadge(item) || "Link";
  }

  return (
    <li className="relative list-none" onContextMenu={onContextMenu}>
      <button type="button" onClick={() => onOpen(item)} className={ROW_CLASS}>
        {thumb}
        <span className="grid min-w-0 gap-0.5">
          <span className="flex min-w-0 items-center gap-2">
            <span className="truncate text-[15.5px] font-semibold tracking-[-0.015em] text-foreground">{shownTitle || title}</span>
            <span className="shrink-0 rounded-full bg-accent-soft px-2.5 py-px text-xs text-muted-strong">{tag}</span>
          </span>
          <span className="truncate text-[13px] text-muted">{[detail, date].filter(Boolean).join(" · ")}</span>
        </span>
        <span className="hidden rounded-lg border border-border px-3 py-1.5 text-[13px] font-medium text-foreground sm:block">Open</span>
      </button>
      {children}
    </li>
  );
}
