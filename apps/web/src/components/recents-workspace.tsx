"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { FolderGlyph } from "@/components/categories/FolderGlyph";

import { ItemCardRouter } from "@/components/items/ItemCardRouter";
import { ChooseSpacesDialog } from "@/components/spaces/ChooseSpacesDialog";
import { SavedItemActions } from "@/components/items/SavedItemActions";
import { ImportedFolderActions } from "@/components/ImportedFolderActions";
import { displayedItemTitle } from "@/components/items/links/link-preview";
import { useLinkEnrichers } from "@/components/items/links/hooks/useLinkEnrichers";
import {
  fetchRecents,
  fetchUploadedFileUrl,
  type RecentItemResponse,
} from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";

const CATEGORY_NAMES: Record<string, string> = {
  links: "Links",
  images: "Images",
  texts: "Texts",
  pdfs: "Other formats",
};

function formatActivity(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.valueOf())
    ? "Saved recently"
    : `Saved ${new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date)}`;
}

export function RecentsWorkspace() {
  const [items, setItems] = useState<RecentItemResponse[]>([]);
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(true);
  const [contextItem, setContextItem] = useState<string | null>(null);

  const onEnricherError = useCallback((message: string) => setStatus(message), []);
  const enrichers = useLinkEnrichers(items, onEnricherError);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const token = await getAccessJwt();
        const recentResponse = await fetchRecents(token);
        if (cancelled) return;
        setItems(recentResponse.items);

      } catch (error) {
        if (!cancelled) {
          setStatus(error instanceof Error ? error.message : "Could not load recent items.");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, []);

  async function openItem(item: RecentItemResponse) {
    if (item.source_domain === "notion.so" && item.content_type === "text") { window.location.assign(`/notion/${item.id}`); return; }
    if (!item.source_url) {
      try { const { url } = await fetchUploadedFileUrl(await getAccessJwt(), item.id); window.open(url, "_blank", "noopener,noreferrer"); } catch (error) { setStatus(error instanceof Error ? error.message : "Could not open item."); }
      return;
    }
    window.open(item.source_url, "_blank", "noopener,noreferrer");
  }


  return (
    <div className="mx-auto w-full max-w-5xl">
      <header className="mb-8">
        <h1 className="text-[40px] font-semibold leading-none tracking-tight text-foreground">
          Recents
        </h1>
        <p className="mt-3 text-sm text-muted">
          Your latest saves and imports. Background sync updates do not change this order.
        </p>
      </header>

      {status ? <p role="status" className="mb-4 text-sm text-muted">{status}</p> : null}
      {loading ? <p className="py-10 text-center text-sm text-muted">Loading recent items…</p> : null}
      {!loading && items.length === 0 ? (
        <div className="rounded-[24px] border border-dashed border-border bg-surface px-6 py-16 text-center">
          <p className="text-sm text-muted">No recent items yet.</p>
        </div>
      ) : null}

      {items.length > 0 ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {items.map((item) => {
            if (item.content_type === "folder" && item.category_id === "imported-folders") return <div key={item.id} className="relative min-w-0"><ImportedFolderActions folderId={item.id} name={item.title || "Imported folder"} onStatus={setStatus} onDeleted={() => setItems(current => current.filter(entry => entry.id !== item.id))} /><Link href={`/categories/imported-folders/${item.id}`} className="block h-full min-w-0 rounded-2xl border border-border bg-surface p-5"><FolderGlyph tone="pdfs" /><h2 className="truncate font-semibold">{item.title || "Imported folder"}</h2><div className="mt-3 flex justify-between gap-2 text-xs text-muted"><span>Imported folder</span><time dateTime={item.activity_at}>{formatActivity(item.activity_at)}</time></div></Link></div>;
            return (
              <article key={item.id} className="relative flex min-w-0 flex-col rounded-2xl border border-border bg-surface p-3" onContextMenu={(event) => { event.preventDefault(); setContextItem(item.id); }}>
                <div className="relative min-w-0">
                  <ItemCardRouter item={item} onOpen={() => void openItem(item)} enrichment={enrichers} />
                  <SavedItemActions item={item} name={displayedItemTitle(item, enrichers.reelCaptions)} onStatus={setStatus} onDeleted={() => setItems(current => current.filter(entry => entry.id !== item.id))} onRenamed={updated => setItems(current => current.map(entry => entry.id === item.id ? { ...entry, ...updated } : entry))} />
                </div>
                {contextItem === item.id && <ChooseSpacesDialog itemId={item.id} onClose={() => setContextItem(null)} onAdded={setStatus} />}
                <div className="flex flex-wrap items-center justify-between gap-2 px-1 pt-3 text-xs text-muted">
                  <span>{CATEGORY_NAMES[item.category_id] ?? item.category_id}</span>
                  <time dateTime={item.activity_at}>{formatActivity(item.activity_at)}</time>
                </div>

              </article>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}
