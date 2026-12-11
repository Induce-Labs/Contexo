"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { FolderGlyph } from "@/components/categories/FolderGlyph";
import { CATEGORY_VIEW_EVENT, readStoredView, type ViewMode } from "@/components/category-view-toggle";
import { fetchLinkSourceSections } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";
import { LINK_SOURCE_FOLDERS } from "@/lib/categories";

export function LinksWorkspace({ categoryName }: { categoryName: string }) {
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [error, setError] = useState("");
  const [view, setView] = useState<ViewMode>(() => readStoredView());
  useEffect(() => {
    let cancelled = false;
    void getAccessJwt().then(fetchLinkSourceSections).then(result => {
      if (!cancelled) setCounts(Object.fromEntries(result.items.map(item => [item.id, item.item_count])));
    }).catch(reason => { if (!cancelled) setError(reason instanceof Error ? reason.message : "Could not load sources."); });
    function onView(event: Event) { const value = (event as CustomEvent<ViewMode>).detail; if (value === "grid" || value === "list") setView(value); }
    window.addEventListener(CATEGORY_VIEW_EVENT, onView);
    return () => { cancelled = true; window.removeEventListener(CATEGORY_VIEW_EVENT, onView); };
  }, []);
  return <section className="rounded-[24px] border border-border bg-surface p-6 shadow-[0_8px_30px_rgba(0,0,0,0.03)]"><h2 className="text-lg font-semibold">{categoryName}</h2><p className="mt-1 text-sm text-muted">Browse saved links by source.</p>{error && <p role="alert" className="mt-4 text-sm text-red-600">{error}</p>}<div className={view === "grid" ? "mt-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-3" : "mt-5 flex flex-col gap-3"}>{LINK_SOURCE_FOLDERS.map(source => <Link key={source.id} href={`/categories/links/sources/${source.id}`} className="block rounded-[20px] border border-border px-5 py-4 hover:border-foreground/20 hover:bg-accent-soft/40"><FolderGlyph tone="links"/><p className="text-sm font-semibold">{source.name}</p><p className="mt-1 text-xs text-muted">{counts[source.id] === undefined ? "Loading…" : `${counts[source.id]} ${counts[source.id] === 1 ? "item" : "items"}`}</p></Link>)}</div></section>;
}
