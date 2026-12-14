import type { ReactNode } from "react";

import type { CategoryTone } from "@/lib/categories";

export type FolderTone = CategoryTone | "notion" | "drive";

const STICKERS: Record<FolderTone, string> = {
  links: "↗",
  images: "▣",
  texts: "Aa",
  pdfs: "PDF",
  notion: "N",
  drive: "▲",
};

/** Maps an imported folder's provider to its folder colour. */
export function providerTone(provider: string | null | undefined): FolderTone {
  if (provider === "notion") return "notion";
  if (provider === "google_drive") return "drive";
  return "pdfs";
}

/**
 * Candy folder: coloured back with a tab, three papers peeking out, frosted front with the name.
 * Purely visual; callers wrap it in their own Link and place action menus over it.
 */
export function FolderCard({
  tone,
  name,
  meta,
  source,
  peek = [],
  note,
  showSticker = true,
}: {
  tone: FolderTone;
  name: string;
  meta?: ReactNode;
  /** Small pill such as "NOTION" or "DRIVE". */
  source?: string;
  /** Up to three labels shown on the peeking papers. */
  peek?: string[];
  /** Short description shown on the frosted front, up to two lines. */
  note?: string;
  /** Hide the decorative sticker when its label would be misleading. */
  showSticker?: boolean;
}) {
  return (
    <span className="cx-folder" style={{ "--c": `var(--fmt-${tone})` } as React.CSSProperties}>
      <span className="cx-folder-back" aria-hidden />
      {[1, 2, 3].map((n) => (
        <span key={n} className={`cx-paper cx-paper-${n}`} aria-hidden>
          {peek[n - 1] ? <b>{peek[n - 1]}</b> : null}
          <i />
          <i />
        </span>
      ))}
      {showSticker ? <span className="cx-sticker" aria-hidden>{STICKERS[tone]}</span> : null}
      <span className="cx-folder-front">
        <span className="truncate font-display text-[15px] font-bold">{name}</span>
        {note ? <span className="line-clamp-2 text-[11px] leading-snug text-foreground/80">{note}</span> : null}
        {meta || source ? (
          <span className="flex min-w-0 flex-wrap items-center gap-1.5 text-[11px] text-foreground/75">
            {source ? (
              <span className="rounded-full bg-surface/75 px-1.5 py-px text-[9px] font-extrabold tracking-wide text-foreground">
                {source}
              </span>
            ) : null}
            {meta}
          </span>
        ) : null}
      </span>
    </span>
  );
}
