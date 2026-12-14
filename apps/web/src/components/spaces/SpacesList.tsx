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

/** Space card: a pastel cover clipped to the card, papers that fan out on hover, then name, description and count. */
function SpaceCard({ space }: { space: SpaceResponse }) {
  const tone = toneFor(space.id);
  const initial = space.name.trim().charAt(0).toUpperCase() || "S";
  return (
    <Link
      href={`/spaces/${space.id}`}
      className="group relative block rounded-[24px] outline-none focus-visible:ring-2 focus-visible:ring-ink focus-visible:ring-offset-4 focus-visible:ring-offset-background"
      style={{ "--c": `var(--fmt-${tone})` } as React.CSSProperties}
    >
      <span className="relative block rounded-[24px] border border-border bg-surface p-3 shadow-[0_18px_36px_-28px_var(--card-shadow)] transition duration-300 ease-out group-hover:-translate-y-1 group-hover:shadow-[0_26px_44px_-26px_var(--card-shadow)] motion-reduce:transition-none motion-reduce:group-hover:translate-y-0">
        {/* Cover */}
        <span
          className="relative block h-36 overflow-hidden rounded-[18px]"
          style={{ background: "linear-gradient(140deg, color-mix(in srgb, var(--c) 46%, var(--surface)), color-mix(in srgb, var(--c) 16%, var(--surface)))" }}
        >
          <span className="absolute bottom-3 left-4 font-display text-6xl font-extrabold leading-none text-foreground/20">{initial}</span>
          {/* Papers: stacked at rest, fanned out on hover */}
          {[
            "right-12 top-6 rotate-[-6deg] group-hover:-translate-x-3 group-hover:rotate-[-13deg]",
            "right-4 top-6 rotate-[5deg] group-hover:translate-x-1 group-hover:rotate-[11deg]",
            "right-8 top-4 group-hover:-translate-y-2",
          ].map((pose, n) => (
            <span key={n} className={`absolute grid h-[84px] w-[60px] content-start gap-1.5 rounded-[9px] bg-[var(--paper)] p-2 shadow-[0_8px_16px_-8px_var(--card-shadow)] transition-transform duration-300 ease-out motion-reduce:transition-none ${pose}`} aria-hidden>
              <span className="block h-1.5 w-3/5 rounded-full" style={{ background: "color-mix(in srgb, var(--c) 75%, var(--paper-line))" }} />
              <span className="block h-1 rounded-full bg-[var(--paper-line)]" />
              <span className="block h-1 w-4/5 rounded-full bg-[var(--paper-line)]" />
              <span className="block h-1 w-3/5 rounded-full bg-[var(--paper-line)]" />
            </span>
          ))}
        </span>
        {/* Paperclip holding the cover */}
        <svg viewBox="0 0 24 56" className="absolute left-7 top-[-10px] z-10 h-12 w-5 origin-top -rotate-12 drop-shadow-[0_3px_3px_var(--card-shadow)] transition-transform duration-300 ease-out group-hover:-rotate-3 motion-reduce:transition-none" fill="none" aria-hidden>
          <path d="M8 40V10a4 4 0 0 1 8 0v34a7 7 0 0 1-14 0V14" stroke="var(--muted)" strokeWidth="2.4" strokeLinecap="round" />
        </svg>
        <span className="block px-1.5 pb-1 pt-3.5">
          <span className="block truncate font-display text-lg font-bold leading-snug text-foreground">{space.name}</span>
          <span className="mt-0.5 line-clamp-2 block min-h-[2.6em] text-[13px] leading-snug text-muted">{space.description || "No description yet"}</span>
          <span className="mt-3 flex items-center justify-between">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-accent-soft px-2.5 py-1 text-[11px] font-bold text-foreground">
              <span className="h-2 w-2 rounded-[3px]" style={{ background: "var(--c)" }} />
              {space.item_count} {space.item_count === 1 ? "item" : "items"}
            </span>
            <span className="inline-flex items-center gap-1 text-xs font-semibold text-muted transition-colors group-hover:text-foreground">
              Open <span aria-hidden className="transition-transform duration-300 group-hover:translate-x-0.5 motion-reduce:transition-none">→</span>
            </span>
          </span>
        </span>
      </span>
    </Link>
  );
}
