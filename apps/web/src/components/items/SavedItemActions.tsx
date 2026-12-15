"use client";

import { useState } from "react";
import { ItemActionsMenu, menuBottomFor } from "@/components/items/ItemActionsMenu";
import { imageDownloadUrl, filenameFromUrl } from "@/components/items/images/ImageCard";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { deleteSavedItem, renameSavedItem, fetchUploadedFileUrl, type ItemResponse } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";
import { ChooseSpacesDialog } from "@/components/spaces/ChooseSpacesDialog";

export function SavedItemActions({ item, name, onDeleted, onRenamed, onRemoveFromSpace, onStatus, onError, inRow = false }: {
  item: ItemResponse; name: string; onDeleted: () => void; onRenamed: (item: ItemResponse) => void;
  onRemoveFromSpace?: () => void; onStatus: (message: string) => void; inRow?: boolean;
  /** Real failures; falls back to onStatus. Info like "Added to Space." always goes to onStatus. */
  onError?: (message: string) => void;
}) {
  const [confirm, setConfirm] = useState(false);
  const [chooseSpace, setChooseSpace] = useState(false);
  const [busy, setBusy] = useState(false);
  const [downloading, setDownloading] = useState(false);
  async function remove() {
    setBusy(true);
    try { await deleteSavedItem(await getAccessJwt(), item.id); setConfirm(false); onDeleted(); }
    catch (error) { (onError ?? onStatus)(error instanceof Error ? error.message : "Could not delete item."); }
    finally { setBusy(false); }
  }
  async function download() {
    const url = imageDownloadUrl(item);
    if (!url) { try { const result = await fetchUploadedFileUrl(await getAccessJwt(), item.id); window.open(result.url, "_blank", "noopener,noreferrer"); } catch (error) { (onError ?? onStatus)(error instanceof Error ? error.message : "Could not download file."); } return; }
    setDownloading(true);
    try {
      const response = await fetch(url, { mode: "cors", credentials: "omit" });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const objectUrl = URL.createObjectURL(await response.blob());
      const link = document.createElement("a"); link.href = objectUrl; link.download = filenameFromUrl(url, item.title || "image"); document.body.appendChild(link); link.click(); link.remove(); URL.revokeObjectURL(objectUrl);
    } catch { window.open(url, "_blank", "noopener,noreferrer"); onStatus("Opened the original image because the download was blocked."); }
    finally { setDownloading(false); }
  }
  return <><ItemActionsMenu itemId={item.id} currentName={name} disabled={busy} onMedia={item.content_type === "image" && !inRow} inRow={inRow} bottom={menuBottomFor(item.content_type)} showDownload={item.content_type === "image" || item.content_type === "file" || (item.content_type === "pdf" && !item.source_url)} downloading={downloading} onDownload={() => void download()} onRename={async title => { const updated = await renameSavedItem(await getAccessJwt(), item.id, title); onRenamed(updated); }} onRemove={() => setConfirm(true)} onRemoveFromSpace={onRemoveFromSpace} onAddToSpace={() => setChooseSpace(true)} />{chooseSpace && <ChooseSpacesDialog itemId={item.id} onClose={() => setChooseSpace(false)} onAdded={onStatus} />}<ConfirmDialog open={confirm} title="Delete this item?" description={`“${name}” will be permanently deleted from Collection and every Space.`} busy={busy} onCancel={() => setConfirm(false)} onConfirm={() => void remove()} /></>;
}
