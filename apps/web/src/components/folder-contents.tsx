"use client";

import { useCallback, useEffect, useState } from "react";

import { ItemCardRouter } from "@/components/items/ItemCardRouter";
import { imageDownloadUrl, filenameFromUrl } from "@/components/items/images/ImageCard";
import { useLinkEnrichers } from "@/components/items/links/hooks/useLinkEnrichers";
import {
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

  function openItem(item: ItemResponse) {
    if (!item.source_url) {
      setStatus("This item has no source URL to open.");
      return;
    }
    window.open(item.source_url, "_blank", "noopener,noreferrer");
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
      <h2 className="text-lg font-semibold tracking-tight text-foreground">{folderName}</h2>
      <p className="mt-1 text-sm text-muted">
        {busy ? "…" : `${items.length} ${items.length === 1 ? "item" : "items"}`}
      </p>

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
        <ul className="mt-5 grid grid-cols-1 items-start gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {items.map((item) => (
            <ItemCardRouter
              key={item.id}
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
                downloadingId,
                onDownloadImage: (next) => void onDownloadImage(next),
              }}
            />
          ))}
        </ul>
      ) : null}
    </section>
  );
}
