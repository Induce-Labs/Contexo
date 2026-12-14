"use client";

import { useState } from "react";

import type { ItemResponse } from "@/lib/api";
import { siteIconUrl } from "@/lib/site-icon";

import { itemFormatBadge } from "../item-format-badge";
import {
  displayedReelCaption,
  genericLinkPreview,
  instagramProfileHandleFromItem,
  linkedInProfileFromItem,
  xProfilePreview,
  youtubePreview,
} from "./link-preview";

type Platform = "youtube" | "linkedin" | "x" | "instagram" | "web";

const SAVED_DATE = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short" });

export function platformOf(item: ItemResponse): Platform {
  const section = item.source_section;
  return section === "youtube" || section === "linkedin" || section === "x" || section === "instagram" ? section : "web";
}

function isPlaceholder(title: string): boolean {
  return !title || /^https?:\/\//i.test(title);
}

export function linkTitle(item: ItemResponse, reelCaption: string | undefined): string {
  const stored = item.title?.trim() ?? "";
  return (
    displayedReelCaption(item, reelCaption) ||
    youtubePreview(item)?.title ||
    linkedInProfileFromItem(item)?.name ||
    (instagramProfileHandleFromItem(item) ? `@${instagramProfileHandleFromItem(item)}` : null) ||
    (isPlaceholder(stored) ? xProfilePreview(item)?.username : null) ||
    genericLinkPreview(item)?.title ||
    (isPlaceholder(stored) ? null : stored) ||
    item.source_domain ||
    "Link"
  );
}

/** Readable address line, e.g. "medium.com/@ana/how-notion-works". */
export function shortAddress(item: ItemResponse): string {
  if (!item.source_url) return item.source_domain || "";
  try {
    const url = new URL(item.source_url);
    const path = decodeURIComponent(url.pathname).replace(/\/$/, "");
    return url.hostname.replace(/^www\./, "") + path;
  } catch {
    return item.source_url;
  }
}

/** Big glossy platform logo, or the site's own icon on a white tile for other websites. */
export function LinkLogo({ item, platform, size = "h-[60px] w-[60px]" }: { item: ItemResponse; platform: Platform; size?: string }) {
  const [iconFailed, setIconFailed] = useState(false);
  const icon = platform === "web" && !iconFailed ? siteIconUrl(item.source_domain, item.source_url) : null;
  return (
    <span className={`cx-logo block shrink-0 ${size}`} aria-hidden>
      {platform === "youtube" ? (
        <svg viewBox="0 0 100 100" className="h-full w-full"><rect x="4" y="16" width="92" height="68" rx="22" fill="#FF0033" /><path d="M41 35 66 50 41 65z" fill="#fff" /></svg>
      ) : platform === "linkedin" ? (
        <svg viewBox="0 0 100 100" className="h-full w-full"><rect x="6" y="6" width="88" height="88" rx="22" fill="#0A66C2" /><path fill="#fff" d="M25 42h11v35H25zM30.5 24a6.3 6.3 0 1 1 0 12.6 6.3 6.3 0 0 1 0-12.6ZM43 42h10.4v4.8c1.5-2.8 5.1-5.7 10.5-5.7 11.2 0 13.3 7.4 13.3 17V77H66.4V60.2c0-4 0-9.2-5.6-9.2s-6.5 4.4-6.5 8.9V77H43z" /></svg>
      ) : platform === "x" ? (
        <svg viewBox="0 0 100 100" className="h-full w-full"><rect x="6" y="6" width="88" height="88" rx="22" fill="#000" /><path fill="#fff" d="M56 45.5 76.6 22h-4.9L53.8 42.4 39.5 22H23l21.6 31.4L23 78h4.9l18.9-21.6L61.8 78H78.3L56 45.5Zm-6.7 7.7-2.2-3.1L29.7 25.7h7.5l14 20.1 2.2 3.1 18.3 26.2h-7.5L49.3 53.2Z" /></svg>
      ) : platform === "instagram" ? (
        <svg viewBox="0 0 100 100" className="h-full w-full"><defs><radialGradient id={`ig-${item.id}`} cx="30%" cy="107%" r="150%"><stop offset="0" stopColor="#fdf497" /><stop offset=".45" stopColor="#fd5949" /><stop offset=".6" stopColor="#d6249f" /><stop offset=".9" stopColor="#285AEB" /></radialGradient></defs><rect x="6" y="6" width="88" height="88" rx="24" fill={`url(#ig-${item.id})`} /><rect x="24" y="24" width="52" height="52" rx="16" fill="none" stroke="#fff" strokeWidth="7" /><circle cx="50" cy="50" r="12.5" fill="none" stroke="#fff" strokeWidth="7" /><circle cx="67" cy="33" r="4" fill="#fff" /></svg>
      ) : icon ? (
        <span className="grid h-full w-full place-items-center rounded-[22px] bg-white">
          {/* eslint-disable-next-line @next/next/no-img-element -- site icon served by our own /api/site-icon route */}
          <img src={icon} alt="" className="h-[58%] w-[58%] object-contain" loading="lazy" referrerPolicy="no-referrer" onError={() => setIconFailed(true)} />
        </span>
      ) : (
        <svg viewBox="0 0 100 100" className="h-full w-full"><rect x="6" y="6" width="88" height="88" rx="24" fill="var(--fmt-links)" /><g fill="none" stroke="#fff" strokeWidth="7" strokeLinecap="round"><path d="M44 57a12 12 0 0 0 17 0l9-9a12 12 0 0 0-17-17l-3 3" /><path d="M56 43a12 12 0 0 0-17 0l-9 9a12 12 0 0 0 17 17l3-3" /></g></svg>
      )}
    </span>
  );
}

/** Link card: glossy logo on the left, title, address, then an Open pill and the save date. Kept short so masonry can stack cards under it. */
export function LinkCard({
  item,
  onOpen,
  reelCaption,
}: {
  item: ItemResponse;
  onOpen: (item: ItemResponse) => void;
  reelCaption?: string;
}) {
  const platform = platformOf(item);
  const badge = itemFormatBadge(item);
  const title = linkTitle(item, reelCaption);
  // The logo already names the platform, so the card shows when it was saved instead.
  const saved = new Date(item.created_at);
  const date = Number.isNaN(saved.getTime()) ? "" : SAVED_DATE.format(saved);
  const action = badge === "Video" || badge === "Reel" ? "Watch" : badge === "Profile" ? "View" : "Open";
  return (
    <li className="flex h-full min-w-0 list-none flex-col">
      <button
        type="button"
        onClick={() => onOpen(item)}
        className="group grid h-full w-full grid-cols-[auto_minmax(0,1fr)] items-center gap-4 rounded-[22px] border border-border bg-surface px-4 py-4 text-left shadow-[0_22px_40px_-30px_var(--card-shadow)] transition-transform duration-300 hover:-translate-y-0.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink focus-visible:ring-offset-2 focus-visible:ring-offset-background motion-reduce:transition-none motion-reduce:hover:translate-y-0"
      >
        <LinkLogo item={item} platform={platform} />
        <span className="grid min-w-0 gap-1">
          <span className="line-clamp-2 font-display text-[15px] font-bold leading-tight text-foreground">{title}</span>
          <span className="flex min-w-0 items-center gap-2">
            <span className="inline-flex shrink-0 rounded-full bg-accent-soft px-2 py-0.5 text-[10px] font-bold text-muted-strong">{badge}</span>
            <span className="truncate text-[11px] text-muted">{shortAddress(item)}</span>
          </span>
          <span className="mt-1 flex items-center gap-2 pr-9">
            <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-ink px-2.5 py-1 text-[11px] font-bold text-on-ink shadow-[0_6px_14px_-6px_var(--card-shadow)]">
              {action}
              <svg viewBox="0 0 24 24" className="h-2.5 w-2.5" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" aria-hidden><path d="M7 17 17 7M9 7h8v8" /></svg>
            </span>
            {date ? <span className="truncate text-[11px] font-semibold text-muted">{date}</span> : null}
          </span>
        </span>
      </button>
    </li>
  );
}
