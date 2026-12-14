"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { FolderCard } from "@/components/categories/FolderCard";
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
  return <section className="rounded-[24px] border border-border bg-surface p-6 shadow-[0_8px_30px_rgba(0,0,0,0.03)]"><h2 className="text-lg font-semibold">{categoryName}</h2><p className="mt-1 text-sm text-muted">Browse saved links by source.</p>{error && <p role="alert" className="mt-4 text-sm text-red-600">{error}</p>}<div className={view === "grid" ? "mt-5 cx-grid" : "mt-5 flex flex-col gap-3"}>{LINK_SOURCE_FOLDERS.map(source => view === "grid" ? <Link key={source.id} href={`/categories/links/sources/${source.id}`} className="block rounded-[24px] outline-none focus-visible:ring-2 focus-visible:ring-ink focus-visible:ring-offset-4 focus-visible:ring-offset-background"><FolderCard tone="links" name={source.name} meta={counts[source.id] === undefined ? "Loading…" : `${counts[source.id]} ${counts[source.id] === 1 ? "item" : "items"}`}/></Link> : <Link key={source.id} href={`/categories/links/sources/${source.id}`} className="group flex min-h-[72px] items-center gap-4 rounded-2xl border border-border bg-background px-4 py-3 transition-colors hover:bg-accent-soft/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink focus-visible:ring-offset-2"><span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-card-links text-foreground"><svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden><path d="M3 7.5A1.5 1.5 0 0 1 4.5 6H10l2 2h7.5A1.5 1.5 0 0 1 21 9.5v8a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 17.5z"/><path d="M3 10h18"/></svg></span><span className="min-w-0 flex-1"><span className="block truncate text-sm font-semibold text-foreground">{source.name}</span><span className="mt-0.5 block text-xs text-muted">Saved links</span></span><span className="shrink-0 text-xs font-medium text-muted">{counts[source.id] === undefined ? "Loading…" : `${counts[source.id]} ${counts[source.id] === 1 ? "item" : "items"}`}</span><span className="text-sm text-muted transition-transform group-hover:translate-x-0.5" aria-hidden>→</span></Link>)}</div></section>;
}
