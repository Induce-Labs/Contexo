"use client";

import { useCallback, useEffect, useState } from "react";

import { ItemActionsMenu } from "@/components/items/ItemActionsMenu";
import { ItemCardRouter } from "@/components/items/ItemCardRouter";
import { imageDownloadUrl, filenameFromUrl } from "@/components/items/images/ImageCard";
import { useLinkEnrichers } from "@/components/items/links/hooks/useLinkEnrichers";
import { displayedItemTitle } from "@/components/items/links/link-preview";
import {
  deleteSavedItem,
  renameSavedItem,
  fetchCategoryItems,
  fetchFolder,
  fetchFolderItems,
  type ItemResponse,
} from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";

type FolderContentsProps = {
  mode: "folder" | "source";
  categoryId: string;
  folderId?: string;
  sourceId?: string;
  initialName: string;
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
}: FolderContentsProps) {
  const [folderName, setFolderName] = useState(initialName);
  const [items, setItems] = useState<ItemResponse[]>([]);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(true);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set());
  const [choosing, setChoosing] = useState(false);
  const [removingSelected, setRemovingSelected] = useState(false);
  const [renamingId, setRenamingId] = useState<string | null>(null);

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

  useEffect(() => {
    let cancelled = false;

    async function load() {
      setBusy(true);
      setStatus("");
      setChoosing(false);
      setSelectedIds(new Set());
      try {
        const accessToken = await getAccessJwt();
        if (mode === "folder") {
          const [folder, itemRes] = await Promise.all([
            fetchFolder(accessToken, folderId!),
            fetchFolderItems(accessToken, folderId!),
          ]);
          if (cancelled) return;
          if (folder.category_id !== categoryId) {
            setStatus("This folder does not belong to this category.");
            setItems([]);
            return;
          }
          setFolderName(folder.name);
          setItems(itemRes.items);
        } else {
          const itemRes = await fetchCategoryItems(accessToken, categoryId, sourceId);
          if (cancelled) return;
          setFolderName(initialName);
          setItems(itemRes.items);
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
  }, [mode, categoryId, folderId, sourceId, initialName]);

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

  function openItem(item: ItemResponse) {
    if (!item.source_url) {
      setStatus("This item has no source URL to open.");
      return;
    }
    window.open(item.source_url, "_blank", "noopener,noreferrer");
  }

  async function onDeleteItem(item: ItemResponse) {
    const label = item.title?.trim() || "this item";
    if (!window.confirm(`Remove “${label}” from Contexo? This deletes the saved item.`)) {
      return;
    }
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
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "Could not delete this item.");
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

  async function onRemoveSelected() {
    const chosen = items.filter((item) => selectedIds.has(item.id));
    if (chosen.length === 0) {
      return;
    }
    const noun = chosen.length === 1 ? "this saved item" : `${chosen.length} saved items`;
    if (!window.confirm(`Remove ${noun} from Contexo? This deletes them.`)) {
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
    }
    if (failures.length > 0) {
      setStatus(
        `Removed ${removed.size} of ${chosen.length}. ${failures.length} failed: ${failures.join("; ")}`,
      );
    }
  }

  async function onDownloadImage(item: ItemResponse) {
    const fileUrl = imageDownloadUrl(item);
    if (!fileUrl) {
      setStatus("This item has no source URL to download.");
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
            {busy ? "…" : `${items.length} ${items.length === 1 ? "item" : "items"}`}
            {!busy && selectedCount > 0 ? ` · ${selectedCount} selected` : ""}
          </p>
        </div>
        {!busy && items.length > 0 ? (
          <div className="flex flex-wrap items-center gap-2">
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
              Select all
            </label>
            {selectedCount > 0 ? (
              <button
                type="button"
                disabled={selectionBusy}
                onClick={() => void onRemoveSelected()}
                className="h-9 rounded-full border border-border bg-surface px-3 text-sm font-semibold text-foreground hover:border-foreground/30 disabled:opacity-60"
              >
                {removingSelected ? "Removing…" : `Remove ${selectedCount}`}
              </button>
            ) : null}
          </div>
        ) : null}
      </div>

      {busy ? <p className="mt-5 text-sm text-muted">Loading…</p> : null}
      {status ? (
        <p className="mt-5 text-sm text-muted" role="alert">
          {status}
        </p>
      ) : null}

      {!busy && items.length === 0 && !status ? (
        <p className="mt-5 text-sm text-muted">No items in this folder yet.</p>
      ) : null}

      {!busy && items.length > 0 ? (
        <div className="mt-5 grid grid-cols-1 items-stretch gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {items.map((item) => (
            <div
              key={item.id}
              className={`relative min-w-0 rounded-xl ${selectedIds.has(item.id) ? "ring-2 ring-foreground" : ""}`}
            >
              <ItemCardRouter
                item={item}
                onOpen={openItem}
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
              />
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
                onRemove={() => void onDeleteItem(item)}
                onDownload={() => void onDownloadImage(item)}
              />
            </div>
          ))}
        </div>
      ) : null}
    </section>
  );
}
