import { useId, type ReactNode } from "react";

import { PlusIcon } from "@/components/icons";
import type { CategoryTone } from "@/lib/categories";

export type FolderTone = CategoryTone | "notion" | "drive";

/** Maps an imported folder's provider to its folder colour. */
export function providerTone(provider: string | null | undefined): FolderTone {
  if (provider === "notion") return "notion";
  if (provider === "google_drive") return "drive";
  return "pdfs";
}

/** Artwork colours per tone: two streaks over a deep base. */
const ART: Record<FolderTone, [string, string, string]> = {
  links: ["#ff8a4c", "#ffd166", "#7a1f2b"],
  images: ["#3f8cff", "#8fe3ff", "#141f52"],
  texts: ["#8b8998", "#d6d6de", "#3b3a46"],
  pdfs: ["#9a6bff", "#ff9ec0", "#22124d"],
  notion: ["#ffc233", "#ff8a4c", "#4a2a0b"],
  drive: ["#ff5f96", "#ffb38f", "#3b1d5e"],
};

const BACK = "M330 60Q330 40 310 40H184C164 40 160 8 136 8H30Q10 8 10 28V232Q10 252 30 252H310Q330 252 330 232Z";
const FRONT = "M330 94Q330 74 310 74H204C180 74 180 108 152 108H30Q10 108 10 128V232Q10 252 30 252H310Q330 252 330 232Z";

/** The square in the folder's lower right corner; callers that need it to do something overlay their own. */
export const FOLDER_BUTTON = "cx-folder-btn";

export function FolderArrow() {
  return (
    <svg viewBox="0 0 24 24" className="h-[38%] w-[38%]" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M7 17 17 7M9 7h8v8" />
    </svg>
  );
}

/**
 * Glass folder: colour artwork in the back, a frosted front with the name, a button in the corner.
 * Purely visual; callers wrap it in their own Link and place action menus or buttons over it.
 */
export function FolderCard({
  tone,
  name,
  meta,
  source,
  note,
  action = "open",
}: {
  tone: FolderTone;
  name: string;
  meta?: ReactNode;
  /** Small pill such as "NOTION" or "DRIVE". */
  source?: string;
  /** Short description shown on the front, up to two lines. */
  note?: string;
  /** "none" leaves the corner free for the caller's own button or menu. */
  action?: "open" | "add" | "none";
}) {
  const id = useId().replace(/[^a-zA-Z0-9]/g, "");
  const [first, second, base] = ART[tone];
  const art = (
    <>
      <rect width="340" height="264" fill={base} />
      <g filter={`url(#blur${id})`} transform="rotate(-32 170 130)">
        <rect x="-20" y="40" width="240" height="46" fill={first} />
        <rect x="90" y="104" width="300" height="40" fill={second} />
        <rect x="-60" y="162" width="260" height="34" fill="#ffffff" opacity=".85" />
        <rect x="150" y="196" width="220" height="44" fill={first} />
        <rect x="40" y="0" width="200" height="22" fill={second} />
      </g>
    </>
  );
  return (
    <span className="cx-folder">
      <svg viewBox="0 0 340 264" className="absolute inset-0 h-full w-full" aria-hidden>
        <defs>
          <filter id={`blur${id}`} x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="17" /></filter>
          <clipPath id={`back${id}`}><path d={BACK} /></clipPath>
          <clipPath id={`front${id}`}><path d={FRONT} /></clipPath>
          <linearGradient id={`glass${id}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="var(--surface)" stopOpacity=".35" />
            <stop offset=".42" stopColor="var(--surface)" stopOpacity=".62" />
            <stop offset=".8" stopColor="var(--surface)" stopOpacity=".98" />
          </linearGradient>
        </defs>
        <path d={BACK} transform="translate(0 6)" fill="#000000" opacity=".08" />
        <g className="cx-folder-back"><g clipPath={`url(#back${id})`}>{art}</g></g>
        <g className="cx-folder-front">
          <g clipPath={`url(#front${id})`}>
            <g transform="translate(14 10) scale(1.04)">{art}</g>
            <rect y="70" width="340" height="190" fill={`url(#glass${id})`} />
          </g>
          <path d={FRONT} fill="none" stroke="#ffffff" strokeOpacity=".6" strokeWidth="1.5" />
        </g>
      </svg>
      <span className="cx-folder-label">
        <span className={`truncate text-[17px] font-semibold tracking-[-0.015em] ${note ? "w-[132%]" : ""}`}>{name}</span>
        {note ? <span className="line-clamp-3 text-[11px] leading-snug text-muted-strong">{note}</span> : null}
        {meta || source ? (
          <span className="flex min-w-0 flex-wrap items-center gap-1.5 text-xs text-muted-strong">
            {source ? <span className="rounded-full bg-surface/80 px-1.5 py-px text-[9px] font-bold tracking-wide text-foreground">{source}</span> : null}
            {meta}
          </span>
        ) : null}
      </span>
      {action === "none" ? null : (
        <span className={FOLDER_BUTTON} aria-hidden>
          {action === "add" ? <PlusIcon className="h-[38%] w-[38%]" /> : <FolderArrow />}
        </span>
      )}
    </span>
  );
}
