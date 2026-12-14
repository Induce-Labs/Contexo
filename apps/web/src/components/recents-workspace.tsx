"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { FolderCard, providerTone } from "@/components/categories/FolderCard";

import { ItemCardRouter } from "@/components/items/ItemCardRouter";
import { Masonry } from "@/components/ui/Masonry";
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
import { useImportFinished } from "@/lib/use-import-finished";

function formatActivity(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.valueOf())
    ? "Saved recently"
    : new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }).format(date);
}

export function RecentsWorkspace() {
  const [items, setItems] = useState<RecentItemResponse[]>([]);
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(true);
  const [contextItem, setContextItem] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  useImportFinished(() => setReloadKey((key) => key + 1));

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
  }, [reloadKey]);

  async function openItem(item: RecentItemResponse) {
    if (item.source_domain === "notion.so" && item.content_type === "text") { window.location.assign(`/recents/notion/${item.id}`); return; }
    if (!item.source_url) {
      try { const { url } = await fetchUploadedFileUrl(await getAccessJwt(), item.id); window.open(url, "_blank", "noopener,noreferrer"); } catch (error) { setStatus(error instanceof Error ? error.message : "Could not open item."); }
      return;
    }
    window.open(item.source_url, "_blank", "noopener,noreferrer");
  }


  return (
    <div className="w-full">
      <header className="mb-7">
        <h1 className="text-[40px] font-bold leading-none text-foreground">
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

      <Masonry items={items}>
            {(item) => {
              if (item.content_type === "folder" && item.category_id === "imported-folders") return <div key={item.id} className="relative min-w-0"><ImportedFolderActions folderId={item.id} name={item.title || "Imported folder"} onStatus={setStatus} onDeleted={() => setItems(current => current.filter(entry => entry.id !== item.id))} /><Link href={`/recents/folders/${item.id}`} className="block min-w-0 rounded-[24px] outline-none focus-visible:ring-2 focus-visible:ring-ink focus-visible:ring-offset-4 focus-visible:ring-offset-background"><FolderCard tone={providerTone(item.source_section)} name={item.title || "Imported folder"} source={item.source_section === "notion" ? "NOTION" : item.source_section === "google_drive" ? "DRIVE" : undefined} meta={<time dateTime={item.activity_at}>{formatActivity(item.activity_at)}</time>} /></Link></div>;
              return (
                <article key={item.id} className="relative flex min-w-0 flex-col" onContextMenu={(event) => { event.preventDefault(); setContextItem(item.id); }}>
                  <div className="relative min-w-0">
                    <ItemCardRouter item={item} onOpen={() => void openItem(item)} enrichment={enrichers} />
                    <SavedItemActions item={item} name={displayedItemTitle(item, enrichers.reelCaptions)} onStatus={setStatus} onDeleted={() => setItems(current => current.filter(entry => entry.id !== item.id))} onRenamed={updated => setItems(current => current.map(entry => entry.id === item.id ? { ...entry, ...updated } : entry))} />
                  </div>
                  {contextItem === item.id && <ChooseSpacesDialog itemId={item.id} onClose={() => setContextItem(null)} onAdded={setStatus} />}
                </article>
              );
            }}
      </Masonry>
    </div>
  );
}
