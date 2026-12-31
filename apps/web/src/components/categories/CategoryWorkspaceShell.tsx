"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";

import { FolderCard } from "@/components/categories/FolderCard";
import {
  CATEGORY_VIEW_EVENT,
  readStoredView,
  type ViewMode,
} from "@/components/category-view-toggle";
import { PlusIcon } from "@/components/icons";
import { FOLDER_MENU_BOTTOM, ItemActionsMenu } from "@/components/items/ItemActionsMenu";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import {
  createFolder,
  deleteFolder,
  fetchCategoryFolders,
  fetchLinkSourceSections,
  type FolderResponse,
  type SourceSectionResponse,
} from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";
import type { CategoryTone } from "@/lib/categories";

export type DisplayFolder = {
  id: string;
  name: string;
  itemCount: number;
  kind: "source" | "user";
};

export type CategoryWorkspaceConfig = {
  categoryId: string;
  categoryName: string;
  tone: CategoryTone;
  description: string;
  emptyMessage: string;
  allowsUploads: boolean;
  /** When true, merge Links system source sections into the folder list. */
  includeLinkSources: boolean;
  buildDisplayFolders: (args: {
    rootFolders: FolderResponse[];
    sections: SourceSectionResponse[];
  }) => DisplayFolder[];
};

export function CategoryWorkspaceShell({ config }: { config: CategoryWorkspaceConfig }) {
  const { categoryId, categoryName, tone } = config;
  const [view, setView] = useState<ViewMode>(() => readStoredView());
  const [token, setToken] = useState<string | null>(null);
  const [folders, setFolders] = useState<FolderResponse[]>([]);
  const [sections, setSections] = useState<SourceSectionResponse[]>([]);
  const [showCreateFolder, setShowCreateFolder] = useState(false);
  const [folderName, setFolderName] = useState("");
  const [parentFolderId, setParentFolderId] = useState<string>("");
  const [status, setStatus] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [deletingFolderId, setDeletingFolderId] = useState<string | null>(null);
  const [pendingFolderDelete, setPendingFolderDelete] = useState<DisplayFolder | null>(null);
  const [apiReady, setApiReady] = useState(false);

  useEffect(() => {
    function onView(event: Event) {
      const detail = (event as CustomEvent<ViewMode>).detail;
      if (detail === "grid" || detail === "list") {
        setView(detail);
      }
    }
    window.addEventListener(CATEGORY_VIEW_EVENT, onView);
    return () => window.removeEventListener(CATEGORY_VIEW_EVENT, onView);
  }, []);

  const refresh = useCallback(
    async (accessToken: string) => {
      const folderRes = await fetchCategoryFolders(accessToken, categoryId);
      setFolders(folderRes.items);
      if (config.includeLinkSources) {
        const sectionRes = await fetchLinkSourceSections(accessToken);
        setSections(sectionRes.items);
      } else {
        setSections([]);
      }
      setApiReady(true);
    },
    [categoryId, config.includeLinkSources],
  );

  useEffect(() => {
    let cancelled = false;
    async function boot() {
      setBusy(true);
      setStatus("");
      setShowCreateFolder(false);
      setFolderName("");
      setParentFolderId("");
      try {
        const accessToken = await getAccessJwt();
        if (cancelled) return;
        setToken(accessToken);
        await refresh(accessToken);
      } catch (error) {
        if (!cancelled) {
          setApiReady(false);
          const message = error instanceof Error ? error.message : "Could not load category data.";
          setStatus(
            message.includes("access token") || message.includes("Unauthorized")
              ? "Could not refresh your session for live folder data. Sign out and sign in again, then reload this page."
              : message,
          );
        }
      } finally {
        if (!cancelled) setBusy(false);
      }
    }
    void boot();
    return () => {
      cancelled = true;
    };
  }, [refresh]);

  const rootFolders = useMemo(
    () => folders.filter((folder) => folder.parent_folder_id === null),
    [folders],
  );

  const displayFolders = useMemo(
    () => config.buildDisplayFolders({ rootFolders, sections }),
    [config, rootFolders, sections],
  );

  function closeCreateFolder() {
    setShowCreateFolder(false);
    setFolderName("");
    setParentFolderId("");
  }

  function requestDeleteFolder(folder: DisplayFolder) {
    if (folder.kind !== "user") {
      return;
    }
    if (folder.name.trim().toLowerCase() === "general") {
      setStatus("The General folder cannot be removed.");
      return;
    }
    setPendingFolderDelete(folder);
  }

  async function deleteFolderNow(folder: DisplayFolder) {
    if (folder.kind !== "user" || !token) {
      setPendingFolderDelete(null);
      return;
    }
    setDeletingFolderId(folder.id);
    setStatus("");
    try {
      await deleteFolder(token, folder.id);
      await refresh(token);
      setPendingFolderDelete(null);
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "Could not delete folder");
      setPendingFolderDelete(null);
    } finally {
      setDeletingFolderId(null);
    }
  }

  async function onCreateFolder() {
    if (!token || !folderName.trim()) return;
    setBusy(true);
    setStatus("");
    try {
      await createFolder(token, {
        category_id: categoryId,
        name: folderName.trim(),
        parent_folder_id: parentFolderId || null,
      });
      closeCreateFolder();
      await refresh(token);
      setStatus("Folder created.");
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "Could not create folder");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-5">
      <section className="rounded-xl border border-border bg-surface p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold tracking-tight text-foreground">Folders</h2>
            <p className="mt-1 text-sm text-muted">{config.description}</p>
          </div>
          {apiReady && token ? (
            <button
              type="button"
              aria-label="Create folder"
              disabled={busy}
              onClick={() => setShowCreateFolder(true)}
              className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-ink text-on-ink shadow-sm transition-opacity hover:opacity-90 disabled:opacity-60"
            >
              <PlusIcon className="h-4 w-4" />
            </button>
          ) : null}
        </div>

        {displayFolders.length === 0 ? (
          <p className="mt-5 text-sm text-muted">{config.emptyMessage}</p>
        ) : (
          <div
            className={
              view === "grid"
                ? "mt-5 cx-grid"
                : "mt-5 flex flex-col gap-3"
            }
          >
            {displayFolders.map((folder) => {
              const href =
                folder.kind === "source"
                  ? `/categories/${categoryId}/sources/${folder.id}`
                  : `/categories/${categoryId}/folders/${folder.id}`;
              return (
                <div key={`${folder.kind}-${folder.id}`} className="relative">
                  <Link
                    href={href}
                    className="block rounded-xl outline-none focus-visible:ring-2 focus-visible:ring-ink focus-visible:ring-offset-4 focus-visible:ring-offset-background"
                  >
                    <FolderCard
                      action={folder.kind === "user" && folder.name.trim().toLowerCase() !== "general" ? "none" : "open"}
                      tone={tone}
                      name={folder.name}
                      meta={`${folder.itemCount} ${folder.itemCount === 1 ? "item" : "items"}${folder.kind === "source" ? " · system" : ""}`}
                    />
                  </Link>
                  {folder.kind === "user" && folder.name.trim().toLowerCase() !== "general" ? (
                    <ItemActionsMenu
                      itemId={folder.id}
                      currentName={folder.name}
                      showRename={false}
                      bottom={FOLDER_MENU_BOTTOM}
                      disabled={deletingFolderId === folder.id}
                      onRemove={() => requestDeleteFolder(folder)}
                    />
                  ) : null}
                </div>
              );
            })}
          </div>
        )}
      </section>

      {status ? <p className="text-sm text-muted">{status}</p> : null}
      {busy ? <p className="text-xs text-muted">Working…</p> : null}

      <ConfirmDialog
        open={pendingFolderDelete !== null}
        title="Delete this folder?"
        description={`“${pendingFolderDelete?.name ?? "Folder"}” will be removed from your library and the database. Saved items stay in Contexo; only this folder and its memberships are deleted.`}
        confirmLabel="Delete folder"
        busy={deletingFolderId !== null}
        onCancel={() => {
          if (deletingFolderId === null) {
            setPendingFolderDelete(null);
          }
        }}
        onConfirm={() => {
          if (pendingFolderDelete) {
            void deleteFolderNow(pendingFolderDelete);
          }
        }}
      />

      {showCreateFolder ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="create-folder-title"
        >
          <button
            type="button"
            aria-label="Close create folder dialog"
            className="absolute inset-0 bg-foreground/30"
            onClick={closeCreateFolder}
          />
          <div className="relative z-10 w-full max-w-md rounded-xl border border-border bg-surface p-6 shadow-[0_20px_60px_rgba(0,0,0,0.12)]">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3
                  id="create-folder-title"
                  className="text-lg font-semibold tracking-tight text-foreground"
                >
                  Create a folder
                </h3>
                <p className="mt-1 text-sm text-muted">Add a folder in {categoryName}.</p>
              </div>
              <button
                type="button"
                aria-label="Close"
                onClick={closeCreateFolder}
                className="inline-flex h-8 w-8 items-center justify-center rounded-full border border-border text-lg leading-none text-foreground hover:bg-accent-soft"
              >
                ×
              </button>
            </div>

            <div className="mt-5 flex flex-col gap-3">
              <label className="flex flex-col gap-1.5 text-sm">
                <span className="font-medium text-foreground">Folder name</span>
                <input
                  autoFocus
                  value={folderName}
                  onChange={(event) => setFolderName(event.target.value)}
                  placeholder="Folder name"
                  className="w-full rounded-full border border-border bg-background px-4 py-2.5 text-sm outline-none focus:border-foreground/30"
                  onKeyDown={(event) => {
                    if (event.key === "Enter") {
                      event.preventDefault();
                      void onCreateFolder();
                    }
                  }}
                />
              </label>
              <label className="flex flex-col gap-1.5 text-sm">
                <span className="font-medium text-foreground">Parent</span>
                <select
                  value={parentFolderId}
                  onChange={(event) => setParentFolderId(event.target.value)}
                  className="rounded-full border border-border bg-background px-4 py-2.5 text-sm outline-none"
                >
                  <option value="">Top-level</option>
                  {rootFolders.map((folder) => (
                    <option key={folder.id} value={folder.id}>
                      Under {folder.name}
                    </option>
                  ))}
                </select>
              </label>
              {!config.allowsUploads ? (
                <p className="text-xs text-muted">
                  Texts are saved from the extension. File upload is not available here.
                </p>
              ) : null}
              <div className="mt-2 flex justify-end gap-2">
                <button
                  type="button"
                  onClick={closeCreateFolder}
                  className="rounded-full border border-border px-4 py-2.5 text-sm font-semibold text-foreground"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={busy || !folderName.trim()}
                  onClick={() => void onCreateFolder()}
                  className="rounded-full bg-ink px-4 py-2.5 text-sm font-semibold text-on-ink disabled:opacity-60"
                >
                  Create
                </button>
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
