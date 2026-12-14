"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { fetchSpaces, type SpaceResponse } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";

export function SpacesList() {
  const [items, setItems] = useState<SpaceResponse[]>([]); const [error, setError] = useState(""); const [loading, setLoading] = useState(true);
  useEffect(() => { let alive = true; void getAccessJwt().then(fetchSpaces).then(r => { if (alive) setItems(r.items); }).catch(e => { if (alive) setError(e instanceof Error ? e.message : "Could not load Spaces."); }).finally(() => { if (alive) setLoading(false); }); return () => { alive = false; }; }, []);
  if (loading) return <p className="text-sm text-muted">Loading Spaces…</p>;
  if (error) return <p role="alert" className="text-sm text-muted">{error}</p>;
  if (!items.length) return <div className="rounded-2xl border border-dashed border-border p-10 text-center"><p className="font-medium">Your Spaces will appear here</p><p className="mt-2 text-sm text-muted">Create a Space to collect items for a project or goal.</p></div>;
  return <div className="cx-grid">{items.map(space => <SpaceCard key={space.id} space={space} />)}</div>;
}

const TONES = ["pdfs", "images", "texts", "links", "notion", "drive"];

/** Stable soft tint per Space, so a Space keeps its colour between visits. */
function toneFor(id: string): string {
  let hash = 0;
  for (const char of id) hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
  return TONES[hash % TONES.length];
}

/** Notebook card: a framed pastel cover clipped on top, then the name and description written on ruled lines. */
function SpaceCard({ space }: { space: SpaceResponse }) {
  const tone = toneFor(space.id);
  const initial = space.name.trim().charAt(0).toUpperCase() || "S";
  return (
    <Link
      href={`/spaces/${space.id}`}
      className="group relative block rounded-[24px] pt-3 outline-none focus-visible:ring-2 focus-visible:ring-ink focus-visible:ring-offset-4 focus-visible:ring-offset-background"
      style={{ "--c": `var(--fmt-${tone})` } as React.CSSProperties}
    >
      <span className="block rounded-[24px] border border-border bg-surface p-3.5 shadow-[0_22px_40px_-30px_var(--card-shadow)] transition-transform duration-300 group-hover:-translate-y-0.5 motion-reduce:transition-none">
        {/* Framed cover, slightly tilted; straightens on hover */}
        <span
          className="relative block h-36 -rotate-[1.5deg] overflow-hidden rounded-[16px] border-[5px] border-surface shadow-[0_12px_22px_-14px_var(--card-shadow)] transition-transform duration-300 group-hover:rotate-0 motion-reduce:transition-none"
          style={{ background: "linear-gradient(135deg, color-mix(in srgb, var(--c) 42%, var(--surface)), color-mix(in srgb, var(--c) 14%, var(--surface)))" }}
        >
          <span className="absolute bottom-2 left-4 font-display text-[84px] font-extrabold leading-[0.85] text-foreground/20">{initial}</span>
          {/* Three papers fanned out, like the papers peeking from folders */}
          {[
            "right-[18%] top-5 -rotate-[8deg]",
            "right-[6%] top-6 rotate-[7deg]",
            "right-[11%] top-3 rotate-0",
          ].map((pose, n) => (
            <span key={n} className={`absolute grid h-[86px] w-[62px] content-start gap-1.5 rounded-[9px] bg-[var(--paper)] p-2 shadow-[0_6px_14px_-6px_var(--card-shadow)] ${pose}`} aria-hidden>
              <span className="block h-1.5 w-3/5 rounded-full" style={{ background: "color-mix(in srgb, var(--c) 70%, var(--paper-line))" }} />
              <span className="block h-1 rounded-full bg-[var(--paper-line)]" />
              <span className="block h-1 w-4/5 rounded-full bg-[var(--paper-line)]" />
              <span className="block h-1 w-3/5 rounded-full bg-[var(--paper-line)]" />
            </span>
          ))}
        </span>
        <svg viewBox="0 0 24 56" className="absolute left-9 top-0 z-10 h-11 w-5 rotate-[8deg] drop-shadow-[0_3px_3px_var(--card-shadow)] transition-transform duration-300 group-hover:rotate-0 motion-reduce:transition-none" fill="none" aria-hidden>
          <path d="M8 40V10a4 4 0 0 1 8 0v34a7 7 0 0 1-14 0V14" stroke="var(--muted)" strokeWidth="2.6" strokeLinecap="round" />
        </svg>
        {/* Ruled writing area: text sits on the lines */}
        <span className="mt-3 block px-1.5 [background-image:repeating-linear-gradient(to_bottom,transparent_0_25px,var(--paper-line)_25px_26px)]">
          <span className="block truncate font-display text-lg font-bold leading-[26px] text-foreground">{space.name}</span>
          <span className="line-clamp-2 block h-[52px] text-[13px] leading-[26px] text-muted">{space.description || "No description yet"}</span>
        </span>
        <span className="mt-3 flex items-center justify-between px-1.5">
          <span className="inline-flex items-center gap-1.5 rounded-full bg-accent-soft px-2.5 py-1 text-[11px] font-bold text-foreground">
            <span className="h-2 w-2 rounded-[3px]" style={{ background: "var(--c)" }} />
            {space.item_count} {space.item_count === 1 ? "item" : "items"}
          </span>
          <span className="text-xs font-semibold text-muted transition-colors group-hover:text-foreground">Open →</span>
        </span>
      </span>
    </Link>
  );
}
