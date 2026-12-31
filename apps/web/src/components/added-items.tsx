"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { FOLDER_BUTTON, FolderCard, providerTone, type FolderTone } from "@/components/categories/FolderCard";
import { ImportedFolderActions } from "@/components/ImportedFolderActions";
import { ItemRow, ROW_CLASS } from "@/components/items/ItemRow";
import { useLinkEnrichers } from "@/components/items/links/hooks/useLinkEnrichers";
import { displayedItemTitle } from "@/components/items/links/link-preview";
import { SavedItemActions } from "@/components/items/SavedItemActions";
import { ChooseSpacesDialog } from "@/components/spaces/ChooseSpacesDialog";
import { FolderOutlineIcon, PlusIcon } from "@/components/icons";
import { UploadFiles } from "@/components/uploads/UploadFiles";
import { PageHeader } from "@/components/ui/PageHeader";
import { useLibraryView, ViewSwitch, type LibraryView } from "@/components/ui/ViewSwitch";
import { apiGet, fetchCategoryItems, fetchRecents, fetchUploadedFileUrl, type ItemResponse } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";
import { CATEGORIES } from "@/lib/categories";
import { IMPORT_FINISHED_EVENT, useImportFinished } from "@/lib/use-import-finished";

/** A row is a recent save (with `activity_at`), an item of one type, or an imported folder. */
type Entry = ItemResponse & { activity_at?: string };
type ImportedFolder = { id: string; name: string; provider: string; item_count: number };

const PAGE_SIZE = 50;
const UPLOAD_LINK = "inline-flex h-10 items-center gap-2 rounded-full bg-ink px-4 text-[13px] font-semibold text-on-ink";

const TYPES: { id: string; name: string; tone: FolderTone; note: string }[] = [
  { id: "imported-folders", name: "Imported folders", tone: "drive", note: "Folders from Google Drive and databases from Notion, kept together." },
  ...CATEGORIES.map((category) => ({ id: category.id, name: category.name, tone: category.tone as FolderTone, note: category.description })),
];

function formatActivity(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.valueOf())
    ? "Saved recently"
    : new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }).format(date);
}

/** Recent saves and the library by type, on one page. `?type=` narrows the list to one type. */
export function AddedItems() {
  const router = useRouter();
  const requested = useSearchParams().get("type");
  const type = TYPES.find((entry) => entry.id === requested);
  const [stored, setStored] = useLibraryView("added-items");
  // A chosen type is always shown as a list; folder view is the choice between types.
  const view: LibraryView = type ? "list" : stored;

  const show = (id?: string) => router.replace(id ? `/recents?type=${id}` : "/recents", { scroll: false });
  function changeView(next: LibraryView) {
    setStored(next);
    if (next === "folder") show();
  }

  return (
    <div className="w-full">
      <PageHeader title="Added Items" description="Your latest saves and imports. Background sync updates do not change this order."
        action={<ViewSwitch view={view} onChange={changeView} />}
      />

      {view === "list" ? (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <div role="group" aria-label="Filter by type" className="flex flex-wrap gap-1.5">
            {[{ id: undefined, name: "All" }, ...TYPES].map((entry) => (
              <button
                key={entry.name}
                type="button"
                aria-pressed={type?.id === entry.id}
                onClick={() => show(entry.id)}
                className={`h-9 rounded-full border px-4 text-[13px] font-medium ${type?.id === entry.id ? "border-ink bg-accent-soft" : "border-border hover:border-foreground/30"}`}
              >
                {entry.name}
              </button>
            ))}
          </div>
          <div className="ml-auto">
            {type && type.id !== "images" && type.id !== "pdfs" ? (
              <Link href={`/categories/${type.id}`} className={UPLOAD_LINK}>
                <PlusIcon className="h-4 w-4" />
                Upload and organise {type.name.toLowerCase()}
              </Link>
            ) : (
              <UploadFiles
                key={type?.id ?? "all"}
                mixed={!type}
                images={type?.id === "images"}
                buttonClass={UPLOAD_LINK}
                onComplete={() => window.dispatchEvent(new Event(IMPORT_FINISHED_EVENT))}
              />
            )}
          </div>
        </div>
      ) : null}

      {view === "folder" ? (
        <div className="cx-grid">
          {TYPES.map((entry) => {
            // The corner button adds to the types that accept it; the others just open.
            const adds = entry.id === "images" || entry.id === "pdfs" || entry.id === "imported-folders";
            return (
              <div key={entry.id} className="relative">
                <Link href={`/categories/${entry.id}`} className="block rounded-[24px] outline-none focus-visible:ring-2 focus-visible:ring-ink">
                  <FolderCard tone={entry.tone} name={entry.name} note={entry.note} action={adds ? "none" : "open"} />
                </Link>
                {entry.id === "imported-folders" ? (
                  <Link href="/connections" aria-label="Import folders from Connections" className={FOLDER_BUTTON}>
                    <PlusIcon className="h-[38%] w-[38%]" />
                  </Link>
                ) : adds ? (
                  <UploadFiles images={entry.id === "images"} trigger={FOLDER_BUTTON} />
                ) : null}
              </div>
            );
          })}
        </div>
      ) : type?.id === "imported-folders" ? (
        <ImportedFolderRows />
      ) : (
        <>
          <ItemRows key={type?.id ?? "all"} categoryId={type?.id} />
        </>
      )}
    </div>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return <p className="rounded-xl border border-dashed border-border px-6 py-14 text-center text-sm text-muted">{children}</p>;
}

function ItemRows({ categoryId }: { categoryId?: string }) {
  const [items, setItems] = useState<Entry[]>([]);
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(true);
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [contextItem, setContextItem] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  useImportFinished(() => setReloadKey((key) => key + 1));

  const onEnricherError = useCallback((message: string) => setStatus(message), []);
  const enrichers = useLinkEnrichers(items, onEnricherError);

  const fetchPage = useCallback(async (offset: number): Promise<Entry[]> => {
    const token = await getAccessJwt();
    return categoryId
      ? (await fetchCategoryItems(token, categoryId, undefined, PAGE_SIZE, offset)).items
      : (await fetchRecents(token, PAGE_SIZE, offset)).items;
  }, [categoryId]);

  useEffect(() => {
    let cancelled = false;
    fetchPage(0)
      .then((page) => { if (!cancelled) { setItems(page); setHasMore(page.length === PAGE_SIZE); } })
      .catch((error) => { if (!cancelled) setStatus(error instanceof Error ? error.message : "Could not load your items."); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [fetchPage, reloadKey]);

  async function loadMore() {
    setLoadingMore(true);
    try {
      const page = await fetchPage(items.length);
      setItems((current) => [...current, ...page.filter((next) => !current.some((entry) => entry.id === next.id))]);
      setHasMore(page.length === PAGE_SIZE);
    } catch (error) { setStatus(error instanceof Error ? error.message : "Could not load more items."); }
    finally { setLoadingMore(false); }
  }

  async function openItem(item: ItemResponse) {
    if (item.source_domain === "notion.so" && item.content_type === "text") { window.location.assign(`/recents/notion/${item.id}`); return; }
    if (!item.source_url) {
      try { const { url } = await fetchUploadedFileUrl(await getAccessJwt(), item.id); window.open(url, "_blank", "noopener,noreferrer"); }
      catch (error) { setStatus(error instanceof Error ? error.message : "Could not open item."); }
      return;
    }
    window.open(item.source_url, "_blank", "noopener,noreferrer");
  }

  const remove = (id: string) => setItems((current) => current.filter((entry) => entry.id !== id));

  return (
    <>
      {status ? <p role="status" className="mb-3 text-sm text-muted">{status}</p> : null}
      {loading ? <p className="py-10 text-center text-sm text-muted">Loading items…</p> : null}
      {!loading && items.length === 0 ? <Empty>No items here yet.</Empty> : null}
      <ul className="flex flex-col gap-2">
        {items.map((item) => item.content_type === "folder" && item.category_id === "imported-folders" ? (
          <FolderRow
            key={item.id}
            id={item.id}
            name={item.title || "Imported folder"}
            provider={item.source_section}
            detail={item.activity_at ? formatActivity(item.activity_at) : ""}
            onStatus={setStatus}
            onDeleted={() => remove(item.id)}
          />
        ) : (
          <ItemRow
              key={item.id}
              onContextMenu={(event) => { event.preventDefault(); setContextItem(item.id); }}
              item={item}
              title={displayedItemTitle(item, enrichers.reelCaptions)}
              date={item.activity_at ? formatActivity(item.activity_at) : undefined}
              onOpen={() => void openItem(item)}
          >
            <SavedItemActions
              inRow
              item={item}
              name={displayedItemTitle(item, enrichers.reelCaptions)}
              onStatus={setStatus}
              onDeleted={() => remove(item.id)}
              onRenamed={(updated) => setItems((current) => current.map((entry) => entry.id === item.id ? { ...entry, ...updated } : entry))}
            />
            {contextItem === item.id && <ChooseSpacesDialog itemId={item.id} onClose={() => setContextItem(null)} onAdded={setStatus} />}
          </ItemRow>
        ))}
      </ul>
      {hasMore ? (
        <div className="mt-4 flex justify-center">
          <button type="button" disabled={loadingMore} onClick={() => void loadMore()} className="rounded-full border border-border px-5 py-2 text-sm font-medium disabled:opacity-60">
            {loadingMore ? "Loading…" : "Load more items"}
          </button>
        </div>
      ) : null}
    </>
  );
}

function FolderRow({ id, name, provider, detail, onStatus, onDeleted }: {
  id: string; name: string; provider: string | null; detail: string; onStatus: (message: string) => void; onDeleted: () => void;
}) {
  const tone = providerTone(provider);
  return (
    <li className="relative list-none">
      <Link href={`/recents/folders/${id}`} className={ROW_CLASS}>
        <span className="grid h-11 w-11 place-items-center rounded-[10px]" style={{ background: `var(--tint-${tone})` }}>
          <FolderOutlineIcon className="h-5 w-5" />
        </span>
        <span className="grid min-w-0 gap-0.5">
          <span className="flex min-w-0 items-center gap-2">
            <span className="truncate text-[15.5px] font-semibold tracking-[-0.015em]">{name}</span>
            <span className="shrink-0 rounded-full bg-accent-soft px-2.5 py-px text-xs text-muted-strong">{provider === "notion" ? "Notion folder" : provider === "google_drive" ? "Drive folder" : "Folder"}</span>
          </span>
          <span className="truncate text-[13px] text-muted">{detail}</span>
        </span>
        <span className="hidden rounded-lg border border-border px-3 py-1.5 text-[13px] font-medium sm:block">Open</span>
      </Link>
      <ImportedFolderActions inRow folderId={id} name={name} onStatus={onStatus} onDeleted={onDeleted} />
    </li>
  );
}

function ImportedFolderRows() {
  const [folders, setFolders] = useState<ImportedFolder[] | null>(null);
  const [status, setStatus] = useState("");
  const [reloadKey, setReloadKey] = useState(0);
  useImportFinished(() => setReloadKey((key) => key + 1));

  useEffect(() => {
    let cancelled = false;
    getAccessJwt()
      .then((token) => apiGet<{ items: ImportedFolder[] }>("/connections/imported-folders", { accessToken: token }))
      .then((data) => { if (!cancelled) setFolders(data.items); })
      .catch((error) => { if (!cancelled) setStatus(error instanceof Error ? error.message : "Could not load imported folders."); });
    return () => { cancelled = true; };
  }, [reloadKey]);

  return (
    <>
      {status ? <p role="status" className="mb-3 text-sm text-muted">{status}</p> : null}
      {!folders && !status ? <p className="py-10 text-center text-sm text-muted">Loading folders…</p> : null}
      {folders?.length === 0 ? <Empty>No imported folders yet. Select a folder from Connections to import it.</Empty> : null}
      <ul className="flex flex-col gap-2">
        {folders?.map((folder) => (
          <FolderRow
            key={folder.id}
            id={folder.id}
            name={folder.name}
            provider={folder.provider}
            detail={`${folder.item_count} ${folder.item_count === 1 ? "item" : "items"}`}
            onStatus={setStatus}
            onDeleted={() => setFolders((current) => current?.filter((entry) => entry.id !== folder.id) ?? null)}
          />
        ))}
      </ul>
    </>
  );
}
