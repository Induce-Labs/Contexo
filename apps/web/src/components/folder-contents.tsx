"use client";

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import { ItemActionsMenu, menuBottomFor } from "@/components/items/ItemActionsMenu";
import { ItemCardRouter } from "@/components/items/ItemCardRouter";
import { ItemRow } from "@/components/items/ItemRow";
import { imageDownloadUrl, filenameFromUrl } from "@/components/items/images/ImageCard";
import { useLinkEnrichers } from "@/components/items/links/hooks/useLinkEnrichers";
import { displayedItemTitle } from "@/components/items/links/link-preview";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { ChooseSpacesDialog } from "@/components/spaces/ChooseSpacesDialog";
import { CATEGORY_VIEW_EVENT, readStoredView, type ViewMode } from "@/components/category-view-toggle";
import {
  deleteSavedItem,
  renameSavedItem,
  fetchCategoryItems,
  fetchFolder,
  fetchFolderItems,
  fetchUploadedFileUrl,
  type ItemResponse,
} from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";
import { useImportFinished } from "@/lib/use-import-finished";

type PendingDelete =
  | { kind: "item"; item: ItemResponse }
  | { kind: "selected" };

const ITEM_PAGE_SIZE = 50;

type FolderContentsProps = {
  mode: "folder" | "source" | "category";
  categoryId: string;
  folderId?: string;
  sourceId?: string;
  initialName: string;
  headerAction?: ReactNode;
  refreshVersion?: number;
};

async function downloadOriginalImage(url: string, filename: string): Promise<void> {
  const response = await fetch(url, { mode: "cors", credentials: "omit" });
  if (!response.ok) {
    throw new Error(`Could not download image (HTTP ${response.status}).`);
  }
  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  try {
    const anchor = document.createElement("a");
    anchor.href = objectUrl;
    anchor.download = filename;
    anchor.rel = "noopener";
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
  } finally {
    URL.revokeObjectURL(objectUrl);
  }
}

/**
 * Thin list shell for folder / source items.
 * Category/platform rendering lives in ItemCardRouter and items/* modules.
 */
export function FolderContents({
  mode,
  categoryId,
  folderId,
  sourceId,
  initialName,
  headerAction,
  refreshVersion,
}: FolderContentsProps) {
  const [contextItem, setContextItem] = useState<string | null>(null);
  const [view, setView] = useState<ViewMode>(() => readStoredView());
  useEffect(() => {
    function onView(event: Event) { const value = (event as CustomEvent<ViewMode>).detail; if (value === "grid" || value === "list") setView(value); }
    window.addEventListener(CATEGORY_VIEW_EVENT, onView);
    return () => window.removeEventListener(CATEGORY_VIEW_EVENT, onView);
  }, []);
  const [folderName, setFolderName] = useState(initialName);
  const [items, setItems] = useState<ItemResponse[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(true);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set());
  const [choosing, setChoosing] = useState(false);
  const [removingSelected, setRemovingSelected] = useState(false);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [pendingDelete, setPendingDelete] = useState<PendingDelete | null>(null);

  const onEnricherError = useCallback((message: string) => {
    setStatus(message);
  }, []);

  const {
    reelCaptions,
    reelCovers,
    profilePhotos,
    linkedInPhotos,
    xAvatars,
    brokenCovers,
    markCoverBroken,
    markProfileThumbBad,
  } = useLinkEnrichers(items, onEnricherError);

  // Reload quietly (no "Loading…", selection kept) when an import finishes, so new items appear right away.
  const [importReload, setImportReload] = useState(0);
  const quietReload = useRef(false);
  useImportFinished(() => { quietReload.current = true; setImportReload((value) => value + 1); });

  useEffect(() => {
    let cancelled = false;

    async function load() {
      const quiet = quietReload.current;
      quietReload.current = false;
      if (!quiet) {
        setBusy(true);
        setStatus("");
        setChoosing(false);
        setSelectedIds(new Set());
      }
      try {
        const accessToken = await getAccessJwt();
        if (mode === "folder") {
          const [folder, itemRes] = await Promise.all([
            fetchFolder(accessToken, folderId!),
            fetchFolderItems(accessToken, folderId!, ITEM_PAGE_SIZE, 0),
          ]);
          if (cancelled) return;
          if (folder.category_id !== categoryId) {
            setStatus("This folder does not belong to this category.");
            setItems([]);
            return;
          }
          setFolderName(folder.name);
          setItems(itemRes.items);
          setHasMore(itemRes.items.length === ITEM_PAGE_SIZE);
        } else {
          const itemRes = await fetchCategoryItems(accessToken, categoryId, sourceId, ITEM_PAGE_SIZE, 0);
          if (cancelled) return;
          setFolderName(initialName);
          setItems(itemRes.items);
          setHasMore(itemRes.items.length === ITEM_PAGE_SIZE);
        }
      } catch (error) {
        if (!cancelled) {
          const message = error instanceof Error ? error.message : "Could not load folder items.";
          setStatus(
            message.includes("access token") || message.includes("Unauthorized")
              ? "Could not refresh your session. Sign out and sign in again, then reload."
              : message,
          );
          setItems([]);
        }
      } finally {
        if (!cancelled) setBusy(false);
      }
    }

    void load();
    return () => {
      cancelled = true;
    };
  }, [mode, categoryId, folderId, sourceId, initialName, refreshVersion, importReload]);

  async function loadMoreItems() {
    if (loadingMore || !hasMore) return;
    setLoadingMore(true);
    try {
      const accessToken = await getAccessJwt();
      const next = mode === "folder"
        ? await fetchFolderItems(accessToken, folderId!, ITEM_PAGE_SIZE, items.length)
        : await fetchCategoryItems(accessToken, categoryId, sourceId, ITEM_PAGE_SIZE, items.length);
      setItems(current => [...current, ...next.items]);
      setHasMore(next.items.length === ITEM_PAGE_SIZE);
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "Could not load more items.");
    } finally {
      setLoadingMore(false);
    }
  }

  const selectedCount = items.filter((item) => selectedIds.has(item.id)).length;
  const allSelected = items.length > 0 && selectedCount === items.length;
  const selectionBusy = removingSelected || deletingId !== null;

  function toggleSelected(itemId: string) {
    setSelectedIds((current) => {
      const next = new Set(current);
      if (next.has(itemId)) {
        next.delete(itemId);
      } else {
        next.add(itemId);
      }
      if (next.size === 0) {
        setChoosing(false);
      }
      return next;
    });
  }

  function toggleSelectAll() {
    if (choosing && allSelected) {
      setSelectedIds(new Set());
      setChoosing(false);
      return;
    }
    setChoosing(true);
    setSelectedIds(new Set(items.map((item) => item.id)));
  }

  async function openItem(item: ItemResponse) {
    if (item.source_domain === "notion.so" && item.content_type === "text") { window.location.assign(`/notion/${item.id}`); return; }
    if (!item.source_url) {
      try { const { url } = await fetchUploadedFileUrl(await getAccessJwt(), item.id); window.open(url, "_blank", "noopener,noreferrer"); } catch (error) { setStatus(error instanceof Error ? error.message : "Could not open item."); }
      return;
    }
    window.open(item.source_url, "_blank", "noopener,noreferrer");
  }

  async function deleteItemNow(item: ItemResponse) {
    setDeletingId(item.id);
    setStatus("");
    try {
      const accessToken = await getAccessJwt();
      await deleteSavedItem(accessToken, item.id);
      setItems((current) => current.filter((entry) => entry.id !== item.id));
      setSelectedIds((current) => {
        if (!current.has(item.id)) {
          return current;
        }
        const next = new Set(current);
        next.delete(item.id);
        return next;
      });
      setPendingDelete(null);
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "Could not delete this item.");
      setPendingDelete(null);
    } finally {
      setDeletingId(null);
    }
  }

  async function onRenameItem(item: ItemResponse, title: string) {
    setRenamingId(item.id);
    setStatus("");
    try {
      const accessToken = await getAccessJwt();
      const updated = await renameSavedItem(accessToken, item.id, title);
      setItems((current) => current.map((entry) => (entry.id === item.id ? updated : entry)));
    } catch (error) {
      const message = error instanceof Error ? error.message : "Could not rename this item.";
      setStatus(message);
      throw error instanceof Error ? error : new Error(message);
    } finally {
      setRenamingId(null);
    }
  }

  async function removeSelectedNow() {
    const chosen = items.filter((item) => selectedIds.has(item.id));
    if (chosen.length === 0) {
      setPendingDelete(null);
      return;
    }
    setRemovingSelected(true);
    setStatus("");
    const removed = new Set<string>();
    const failures: string[] = [];
    try {
      const accessToken = await getAccessJwt();
      for (const item of chosen) {
        const label = item.title?.trim() || item.id;
        try {
          await deleteSavedItem(accessToken, item.id);
          removed.add(item.id);
        } catch (error) {
          const message = error instanceof Error ? error.message : "delete failed";
          failures.push(`${label}: ${message}`);
        }
      }
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "Could not remove the selected items.");
      setPendingDelete(null);
      return;
    } finally {
      if (removed.size > 0) {
        setItems((current) => current.filter((entry) => !removed.has(entry.id)));
        setSelectedIds((current) => {
          const next = new Set(current);
          for (const id of removed) {
            next.delete(id);
          }
          return next;
        });
      }
      setRemovingSelected(false);
      setPendingDelete(null);
    }
    if (failures.length > 0) {
      setStatus(
        `Removed ${removed.size} of ${chosen.length}. ${failures.length} failed: ${failures.join("; ")}`,
      );
    }
  }

  function confirmPendingDelete() {
    if (!pendingDelete) {
      return;
    }
    if (pendingDelete.kind === "item") {
      void deleteItemNow(pendingDelete.item);
      return;
    }
    void removeSelectedNow();
  }

  async function onDownloadImage(item: ItemResponse) {
    const fileUrl = imageDownloadUrl(item);
    if (!fileUrl) {
      try { const { url } = await fetchUploadedFileUrl(await getAccessJwt(), item.id); window.open(url, "_blank", "noopener,noreferrer"); } catch (error) { setStatus(error instanceof Error ? error.message : "Could not download image."); }
      return;
    }
    setDownloadingId(item.id);
    setStatus("");
    const filename = filenameFromUrl(fileUrl, item.title || "image");
    try {
      await downloadOriginalImage(fileUrl, filename);
    } catch (error) {
      window.open(fileUrl, "_blank", "noopener,noreferrer");
      setStatus(
        error instanceof Error
          ? `Opened original in a new tab (download blocked: ${error.message})`
          : "Opened original in a new tab because in-browser download was blocked.",
      );
    } finally {
      setDownloadingId(null);
    }
  }

  return (
    <section className="rounded-[24px] border border-border bg-surface p-6 shadow-[0_8px_30px_rgba(0,0,0,0.03)]">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold tracking-tight text-foreground">{folderName}</h2>
          <p className="mt-1 text-sm text-muted">
            {busy ? "…" : `${items.length}${hasMore ? "+" : ""} ${items.length === 1 && !hasMore ? "item" : "items"}`}
            {!busy && selectedCount > 0 ? ` · ${selectedCount} selected` : ""}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {headerAction}
          {!busy && items.length > 0 ? (
            <>
            <label className="flex h-9 cursor-pointer items-center gap-2 rounded-full border border-border bg-surface px-3 text-sm font-medium text-foreground">
              <input
                type="checkbox"
                className="h-4 w-4 accent-foreground"
                checked={allSelected}
                ref={(node) => {
                  if (node) {
                    node.indeterminate = selectedCount > 0 && !allSelected;
                  }
                }}
                disabled={selectionBusy}
                onChange={toggleSelectAll}
              />
              Select loaded
            </label>
            {selectedCount > 0 ? (
              <button
                type="button"
                disabled={selectionBusy}
                onClick={() => setPendingDelete({ kind: "selected" })}
                className="h-9 rounded-full border border-border bg-surface px-3 text-sm font-semibold text-foreground hover:border-foreground/30 disabled:opacity-60"
              >
                {removingSelected ? "Removing…" : `Remove ${selectedCount}`}
              </button>
            ) : null}
            </>
          ) : null}
        </div>
      </div>

      {busy ? <p className="mt-5 text-sm text-muted">Loading…</p> : null}
      {status ? (
        <p className="mt-5 text-sm text-muted" role="alert">
          {status}
        </p>
      ) : null}

      {!busy && items.length === 0 && !status ? (
        <p className="mt-5 text-sm text-muted">{mode === "category" ? "No saved items yet." : "No items here yet."}</p>
      ) : null}

      {!busy && items.length > 0 ? (
        <div className={view === "grid" ? "mt-5 cx-grid" : "mt-5 flex flex-col gap-2.5"}>
          {items.map((item) => (
            <div
              key={item.id}
              onContextMenu={(event) => { event.preventDefault(); setContextItem(item.id); }}
              className={`relative min-w-0 rounded-[26px] ${selectedIds.has(item.id) ? "ring-2 ring-ink ring-offset-2 ring-offset-background" : ""}`}
            >
              {contextItem === item.id && <ChooseSpacesDialog itemId={item.id} onClose={() => setContextItem(null)} onAdded={setStatus} />}
              {view === "list" ? <ItemRow item={item} onOpen={(item) => void openItem(item)} /> : <ItemCardRouter
                item={item}
                onOpen={(item) => void openItem(item)}
                enrichment={{
                  reelCaptions,
                  reelCovers,
                  profilePhotos,
                  linkedInPhotos,
                  xAvatars,
                  brokenCovers,
                  markCoverBroken,
                  markProfileThumbBad,
                }}
              />}
              {choosing ? (
                <label className="absolute left-2 top-2 z-20 inline-flex cursor-pointer items-center gap-2 rounded-full border border-border bg-surface/95 px-2.5 py-1 text-xs font-medium text-foreground shadow-sm">
                  <input
                    type="checkbox"
                    className="h-4 w-4 accent-foreground"
                    checked={selectedIds.has(item.id)}
                    disabled={selectionBusy}
                    aria-label={`Select ${item.title?.trim() || "item"}`}
                    onChange={() => toggleSelected(item.id)}
                  />
                  {selectedIds.has(item.id) ? "Selected" : "Select"}
                </label>
              ) : null}
              <ItemActionsMenu
                itemId={item.id}
                currentName={displayedItemTitle(item, reelCaptions)}
                disabled={selectionBusy || renamingId === item.id}
                showDownload={item.content_type === "image"}
                downloading={downloadingId === item.id}
                onRename={(title) => onRenameItem(item, title)}
                onRemove={() => setPendingDelete({ kind: "item", item })}
                onDownload={() => void onDownloadImage(item)}
                inRow={view === "list"}
                bottom={menuBottomFor(item.content_type)}
                onMedia={item.content_type === "image" && view !== "list"}
                onAddToSpace={() => setContextItem(item.id)}
              />
            </div>
          ))}
        </div>
      ) : null}

      {!busy && hasMore ? (
        <div className="mt-6 flex justify-center">
          <button type="button" onClick={() => void loadMoreItems()} disabled={loadingMore} className="rounded-full border border-border px-5 py-2 text-sm font-medium disabled:opacity-60">
            {loadingMore ? "Loading…" : "Load more items"}
          </button>
        </div>
      ) : null}

      <ConfirmDialog
        open={pendingDelete !== null}
        title={
          pendingDelete?.kind === "selected"
            ? `Delete ${selectedCount} ${selectedCount === 1 ? "item" : "items"}?`
            : "Delete this item?"
        }
        description={
          pendingDelete?.kind === "selected"
            ? `This permanently deletes ${selectedCount === 1 ? "the selected item" : "the selected items"} from your Contexo library and the database. This cannot be undone.`
            : `“${pendingDelete?.kind === "item" ? pendingDelete.item.title?.trim() || "Untitled" : "Untitled"}” will be permanently deleted from your Contexo library and the database. This cannot be undone.`
        }
        confirmLabel="Delete"
        busy={removingSelected || deletingId !== null}
        onCancel={() => {
          if (!removingSelected && deletingId === null) {
            setPendingDelete(null);
          }
        }}
        onConfirm={confirmPendingDelete}
      />
    </section>
  );
}
