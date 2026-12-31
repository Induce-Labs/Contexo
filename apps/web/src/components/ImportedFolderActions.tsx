"use client";

import { useState } from "react";
import { FOLDER_MENU_BOTTOM, ItemActionsMenu } from "@/components/items/ItemActionsMenu";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { ChooseSpacesDialog } from "@/components/spaces/ChooseSpacesDialog";
import { deleteImportedFolder } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";

export function ImportedFolderActions({ folderId, name, onDeleted, onStatus, inRow = false }: { folderId: string; name: string; onDeleted: () => void; onStatus: (message: string) => void; inRow?: boolean }) {
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [chooseSpace, setChooseSpace] = useState(false);
  async function remove() {
    setBusy(true);
    try { await deleteImportedFolder(await getAccessJwt(), folderId); setConfirm(false); onDeleted(); }
    catch (error) { onStatus(error instanceof Error ? error.message : "Could not delete folder."); }
    finally { setBusy(false); }
  }
  return <>
    <ItemActionsMenu itemId={folderId} currentName={name} disabled={busy} showRename={false} inRow={inRow} bottom={FOLDER_MENU_BOTTOM} onRemove={() => setConfirm(true)} onAddToSpace={() => setChooseSpace(true)} />
    {chooseSpace && <ChooseSpacesDialog folderId={folderId} onClose={() => setChooseSpace(false)} onAdded={onStatus} />}
    <ConfirmDialog open={confirm} title="Delete this folder?" description={`“${name}” and everything imported into it will be deleted from Contexo. The original in Google Drive or Notion is not touched.`} busy={busy} onCancel={() => setConfirm(false)} onConfirm={() => void remove()} />
  </>;
}
