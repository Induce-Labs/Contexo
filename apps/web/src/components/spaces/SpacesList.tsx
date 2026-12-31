"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { FolderCard, type FolderTone } from "@/components/categories/FolderCard";
import { useLibraryView } from "@/components/ui/ViewSwitch";
import { fetchSpaces, type SpaceResponse } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";

export function SpacesList() {
  const [view] = useLibraryView("collections");
  const [items, setItems] = useState<SpaceResponse[]>([]); const [error, setError] = useState(""); const [loading, setLoading] = useState(true);
  useEffect(() => { let alive = true; void getAccessJwt().then(fetchSpaces).then(r => { if (alive) setItems(r.items); }).catch(e => { if (alive) setError(e instanceof Error ? e.message : "Could not load Collections."); }).finally(() => { if (alive) setLoading(false); }); return () => { alive = false; }; }, []);
  if (loading) return <p className="text-sm text-muted">Loading Collections…</p>;
  if (error) return <p role="alert" className="text-sm text-muted">{error}</p>;
  if (!items.length) return <div className="rounded-2xl border border-dashed border-border p-10 text-center"><p className="font-medium">Your Collections will appear here</p><p className="mt-2 text-sm text-muted">Create a collection to collect items for a project or goal.</p></div>;
  return (
    <>
      {view === "folder" ? (
        <div className="cx-grid">
          {items.map(space => (
            <Link key={space.id} href={`/spaces/${space.id}`} className="block rounded-[24px] outline-none focus-visible:ring-2 focus-visible:ring-ink">
              <FolderCard tone={toneFor(space.id)} name={space.name} meta={countOf(space)} />
            </Link>
          ))}
        </div>
      ) : (
        <ul className="overflow-hidden rounded-xl border border-border bg-surface">
          {items.map(space => (
            <li key={space.id} className="border-t border-border first:border-t-0">
              <Link href={`/spaces/${space.id}`} className="flex items-center gap-3.5 px-4 py-4 outline-none hover:bg-accent-soft/50 focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ink">
                <span className="grid h-10 w-10 shrink-0 place-items-center rounded-[10px] text-sm font-semibold" style={{ background: `var(--tint-${toneFor(space.id)})` }}>
                  {space.name.trim().charAt(0).toUpperCase() || "C"}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[15.5px] font-semibold tracking-[-0.015em]">{space.name}</span>
                  <span className="block truncate text-[13px] text-muted">{space.description || "No description yet"}</span>
                </span>
                <span className="shrink-0 rounded-full bg-accent-soft px-2.5 py-1 text-xs text-muted-strong">{countOf(space)}</span>
                <span className="hidden shrink-0 text-[13px] font-medium sm:block">Open <span aria-hidden>→</span></span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

const TONES: FolderTone[] = ["pdfs", "images", "texts", "links", "notion", "drive"];

/** Stable soft tint per collection, so it keeps its colour between visits. */
function toneFor(id: string): FolderTone {
  let hash = 0;
  for (const char of id) hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
  return TONES[hash % TONES.length];
}

function countOf(space: SpaceResponse): string {
  return `${space.item_count} ${space.item_count === 1 ? "item" : "items"}`;
}
