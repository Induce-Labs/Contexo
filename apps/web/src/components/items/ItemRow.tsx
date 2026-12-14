"use client";

import type { ItemResponse } from "@/lib/api";
import { getImageUrl, getTextBody, displayImageSrc } from "@/lib/item-fields";

import { LinkLogo, linkTitle, platformOf, shortAddress } from "./links/LinkCard";
import { fileKind, Glyph } from "./pdfs/PdfCard";

const SAVED_DATE = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short" });

/** One list row per item: same height for every format, small format thumbnail, title, one detail line, date. */
export function ItemRow({ item, onOpen }: { item: ItemResponse; onOpen: (item: ItemResponse) => void }) {
  const saved = new Date(item.created_at);
  const date = Number.isNaN(saved.getTime()) ? "" : SAVED_DATE.format(saved);
  let thumb: React.ReactNode;
  let title = item.title?.trim() || item.source_domain || "Untitled";
  let detail = "";

  if (item.content_type === "image") {
    const url = getImageUrl(item);
    thumb = url ? (
      // eslint-disable-next-line @next/next/no-img-element -- saved image URL
      <img src={displayImageSrc(url)} alt="" className="h-11 w-11 rounded-xl object-cover" loading="lazy" referrerPolicy="no-referrer" />
    ) : (
      <span className="grid h-11 w-11 place-items-center rounded-xl text-white" style={{ background: "var(--fmt-images)" }}>
        <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden><rect x="3" y="4" width="18" height="16" rx="3" /><circle cx="9" cy="10" r="2" /><path d="m21 16-5-5-8 8" /></svg>
      </span>
    );
    detail = "Image";
  } else if (item.content_type === "text") {
    const notion = item.source_domain === "notion.so";
    thumb = (
      <span className="grid h-11 w-11 place-items-center rounded-xl font-display text-sm font-extrabold" style={{ background: notion ? "var(--fmt-notion)" : "var(--fmt-texts)", color: "var(--sticker-fg)" }}>
        {notion ? "N" : "Aa"}
      </span>
    );
    detail = getTextBody(item)?.replace(/\s+/g, " ").slice(0, 120) || (notion ? "Notion page" : "Text");
  } else if (item.content_type === "pdf" || item.content_type === "file") {
    const kind = fileKind(item);
    thumb = (
      <span className="grid h-11 w-11 place-items-center rounded-xl text-white" style={{ background: kind.color }}>
        <span className="grid place-items-center gap-0.5 [&_svg]:h-4 [&_svg]:w-4"><Glyph kind={kind.glyph} /><b className="text-[8px] font-extrabold leading-none">{kind.label}</b></span>
      </span>
    );
    detail = kind.name;
  } else {
    thumb = <LinkLogo item={item} platform={platformOf(item)} size="h-11 w-11" />;
    title = linkTitle(item, undefined);
    detail = shortAddress(item);
  }

  return (
    <li className="list-none">
      <button
        type="button"
        onClick={() => onOpen(item)}
        className="grid h-[68px] w-full grid-cols-[44px_minmax(0,1fr)_auto] items-center gap-3.5 rounded-2xl border border-border bg-surface py-3 pl-3 pr-14 text-left transition-colors hover:border-foreground/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink focus-visible:ring-offset-2 focus-visible:ring-offset-background"
      >
        {thumb}
        <span className="grid min-w-0">
          <span className="truncate font-display text-[15px] font-bold text-foreground">{title}</span>
          <span className="truncate text-xs text-muted">{detail}</span>
        </span>
        <span className="hidden text-xs font-semibold tabular-nums text-muted sm:block">{date}</span>
      </button>
    </li>
  );
}
