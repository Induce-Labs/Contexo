"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { navContext } from "@/lib/nav-context";
import { apiGet, fetchUploadedFileUrl, type ItemResponse } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";
import { FolderCard, providerTone } from "@/components/categories/FolderCard";
import { ItemCardRouter } from "@/components/items/ItemCardRouter";
import { SavedItemActions } from "@/components/items/SavedItemActions";
import { ImportedFolderActions } from "@/components/ImportedFolderActions";
import { displayedItemTitle } from "@/components/items/links/link-preview";
import { useLinkEnrichers } from "@/components/items/links/hooks/useLinkEnrichers";
import { UpdatesPanel } from "@/components/connections/UpdatesPanel";
import { useImportFinished } from "@/lib/use-import-finished";

type Folder = { id: string; name: string; provider: string; item_count: number };
type Detail = { id: string; name: string; provider: string; items: ItemResponse[]; has_more: boolean };

export function ImportedFolders({ folderId }: { folderId?: string }) {
  const router = useRouter();
  const nav = navContext(usePathname());
  const [folders, setFolders] = useState<Folder[]>([]);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [loading, setLoading] = useState(true);
  const [message, setMessage] = useState("");
  const [loadFailed, setLoadFailed] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const quiet = useRef(false);
  useImportFinished(() => { quiet.current = true; setAttempt((value) => value + 1); });
  const onError = useCallback((value: string) => setMessage(value), []);
  const enrichers = useLinkEnrichers(detail?.items || [], onError);
  useEffect(() => {
    let cancelled = false;
    async function load() {
      // A reload after an import finishes keeps the current view instead of flashing "Loading…".
      if (!quiet.current) setLoading(true);
      quiet.current = false;
      setLoadFailed(false);
      try {
        const token = await getAccessJwt();
        if (folderId) {
          const data = await apiGet<Detail>(`/connections/imported-folders/${encodeURIComponent(folderId)}?limit=50&offset=0`, { accessToken: token });
          if (!cancelled) setDetail(data);
        } else {
          const data = await apiGet<{ items: Folder[] }>("/connections/imported-folders", { accessToken: token });
          if (!cancelled) setFolders(data.items);
        }
      } catch (error) { if (!cancelled) { setLoadFailed(true); setMessage(error instanceof Error ? error.message : "Could not load imported folders."); } }
      finally { if (!cancelled) setLoading(false); }
    }
    void load();
    return () => { cancelled = true; };
  }, [folderId, attempt]);

  async function loadMoreItems() {
    if (!folderId || !detail?.has_more || loadingMore) return;
    setLoadingMore(true);
    try {
      const token = await getAccessJwt();
      const next = await apiGet<Detail>(`/connections/imported-folders/${encodeURIComponent(folderId)}?limit=50&offset=${detail.items.length}`, { accessToken: token });
      setDetail(current => current ? { ...current, items: [...current.items, ...next.items], has_more: next.has_more } : current);
    } catch (error) { setMessage(error instanceof Error ? error.message : "Could not load more files."); }
    finally { setLoadingMore(false); }
  }

  async function openItem(item: ItemResponse) {
    if (item.source_domain === "notion.so" && item.content_type === "text") { router.push(`${nav.notionBase}/${item.id}`); return; }
    try { const { url } = await fetchUploadedFileUrl(await getAccessJwt(), item.id); window.open(url, "_blank", "noopener,noreferrer"); }
    catch (error) { setMessage(error instanceof Error ? error.message : "Could not open this file."); }
  }

  return <div className="w-full"><Link className="text-sm text-muted hover:text-foreground" href={nav.backHref ?? (folderId ? "/categories/imported-folders" : "/categories")}>← {nav.backLabel ?? (folderId ? "Imported folders" : "Collection")}</Link><div className="mt-5 rounded-[24px] border border-border bg-surface p-6 shadow-[0_8px_30px_rgba(0,0,0,0.03)]"><h1 className="text-2xl font-semibold">{folderId ? detail?.name || "Imported folder" : "Imported folders"}</h1><p className="mt-2 text-sm text-muted">{folderId ? "Files saved in this folder." : "Folders and databases imported from your connections."}</p>{folderId && <UpdatesPanel folderId={folderId} />}{message && <p role="status" className="mt-4 text-sm text-muted">{message}</p>}{loading ? <p className="mt-6 text-sm text-muted">Loading…</p> : loadFailed ? <button type="button" className="mt-4 rounded-full border border-border px-4 py-2 text-sm" onClick={() => { setMessage(""); setAttempt(value => value + 1); }}>Try again</button> : folderId ? <><div className="mt-6 cx-grid">{detail?.items.length ? detail.items.map(item => <article key={item.id} className="relative"><ItemCardRouter item={item} onOpen={() => void openItem(item)} enrichment={enrichers} /><SavedItemActions item={item} name={displayedItemTitle(item, enrichers.reelCaptions)} onStatus={setMessage} onDeleted={() => setDetail(current => current ? { ...current, items: current.items.filter(value => value.id !== item.id) } : current)} onRenamed={updated => setDetail(current => current ? { ...current, items: current.items.map(value => value.id === item.id ? { ...value, ...updated } : value) } : current)} /></article>) : <p className="text-sm text-muted">No files are available in this folder.</p>}</div>{detail?.has_more&&<div className="mt-6 flex justify-center"><button type="button" onClick={()=>void loadMoreItems()} disabled={loadingMore} className="rounded-full border border-border px-5 py-2 text-sm font-medium disabled:opacity-60">{loadingMore?"Loading…":"Load more items"}</button></div>}</> : <div className="mt-6 cx-grid">{folders.length ? folders.map(folder => <div key={folder.id} className="relative"><ImportedFolderActions folderId={folder.id} name={folder.name} onStatus={setMessage} onDeleted={() => setFolders(current => current.filter(value => value.id !== folder.id))} /><Link href={`/categories/imported-folders/${folder.id}`} className="block rounded-[24px] outline-none focus-visible:ring-2 focus-visible:ring-ink focus-visible:ring-offset-4 focus-visible:ring-offset-background"><FolderCard tone={providerTone(folder.provider)} name={folder.name} source={folder.provider === "notion" ? "NOTION" : "DRIVE"} meta={`${folder.item_count} ${folder.item_count === 1 ? "item" : "items"}`} /></Link></div>) : <p className="text-sm text-muted">No imported folders yet. Select a folder from Connections to import it.</p>}</div>}</div></div>;
}
