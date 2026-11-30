"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";

import {
  CATEGORY_VIEW_EVENT,
  readStoredView,
  type ViewMode,
} from "@/components/category-view-toggle";
import {
  createFolder,
  fetchCategoryFolders,
  fetchLinkSourceSections,
  type FolderResponse,
  type SourceSectionResponse,
} from "@/lib/api";
import { PlusIcon } from "@/components/icons";
import { getAccessJwt } from "@/lib/auth/access-token";
import { DEMO_LINK_ITEMS, LINK_SOURCE_FOLDERS } from "@/lib/categories";

type CategoryWorkspaceProps = {
  categoryId: string;
  categoryName: string;
};

type DisplayFolder = {
  id: string;
  name: string;
  itemCount: number;
  kind: "source" | "user";
};

function FolderGlyph() {
  return (
    <div className="relative mb-4 h-16 w-[4.75rem]">
      <div className="absolute left-0 top-2 h-12 w-[4.75rem] rounded-md bg-folder shadow-sm" />
      <div className="absolute left-0 top-0 h-4 w-10 rounded-t-md bg-[#cbb28f]" />
      <span className="absolute inset-x-0 top-7 text-center text-[9px] font-semibold tracking-[0.18em] text-[#8d734d] opacity-80">
        CONTEXO
      </span>
    </div>
  );
}

export function CategoryWorkspace({ categoryId, categoryName }: CategoryWorkspaceProps) {
  const [view, setView] = useState<ViewMode>(() => readStoredView());
  const [token, setToken] = useState<string | null>(null);
  const [folders, setFolders] = useState<FolderResponse[]>([]);
  const [sections, setSections] = useState<SourceSectionResponse[]>([]);
  const [showCreateFolder, setShowCreateFolder] = useState(false);
  const [folderName, setFolderName] = useState("");
  const [parentFolderId, setParentFolderId] = useState<string>("");
  const [status, setStatus] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [apiReady, setApiReady] = useState(false);

  const allowsUploads = categoryId !== "texts";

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
      if (categoryId === "links") {
        const sectionRes = await fetchLinkSourceSections(accessToken);
        setSections(sectionRes.items);
      } else {
        setSections([]);
      }
      setApiReady(true);
    },
    [categoryId],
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

  const sectionCountMap = useMemo(() => {
    const map = new Map<string, number>();
    for (const section of sections) {
      map.set(section.id, section.item_count);
    }
    return map;
  }, [sections]);

  const displayFolders = useMemo((): DisplayFolder[] => {
    if (categoryId === "links") {
      const sourceFolders: DisplayFolder[] = LINK_SOURCE_FOLDERS.map((folder) => {
        const liveCount = sectionCountMap.get(folder.id);
        const demoCount =
          liveCount === undefined
            ? DEMO_LINK_ITEMS.filter((item) => item.sourceSection === folder.id).length
            : liveCount;
        return {
          id: folder.id,
          name: folder.name,
          itemCount: liveCount ?? demoCount,
          kind: "source",
        };
      });
      const userFolders: DisplayFolder[] = rootFolders.map((folder) => ({
        id: folder.id,
        name: folder.name,
        itemCount: folder.item_count ?? 0,
        kind: "user",
      }));
      return [...sourceFolders, ...userFolders];
    }

    return rootFolders.map((folder) => ({
      id: folder.id,
      name: folder.name,
      itemCount: folder.item_count ?? 0,
      kind: "user" as const,
    }));
  }, [categoryId, rootFolders, sectionCountMap]);

  function closeCreateFolder() {
    setShowCreateFolder(false);
    setFolderName("");
    setParentFolderId("");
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
      <section className="rounded-[24px] border border-border bg-surface p-6 shadow-[0_8px_30px_rgba(0,0,0,0.03)]">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold tracking-tight text-foreground">Folders</h2>
            {categoryId === "links" ? (
              <p className="mt-1 text-sm text-muted">
                System source folders plus any folders you create.
              </p>
            ) : categoryId === "texts" ? (
              <p className="mt-1 text-sm text-muted">
                Saved selections appear in General after you add your first text.
              </p>
            ) : (
              <p className="mt-1 text-sm text-muted">Folders in {categoryName}.</p>
            )}
          </div>
          {apiReady && token ? (
            <button
              type="button"
              aria-label="Create folder"
              disabled={busy}
              onClick={() => setShowCreateFolder(true)}
              className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-[#E6E0FB] text-foreground shadow-sm transition-opacity hover:opacity-90 disabled:opacity-60"
            >
              <PlusIcon className="h-4 w-4" />
            </button>
          ) : null}
        </div>

        {displayFolders.length === 0 ? (
          <p className="mt-5 text-sm text-muted">
            {categoryId === "texts"
              ? "No texts yet. Save a selection from the extension to create the General folder."
              : categoryId === "images"
                ? "No images yet. Right-click an image in the browser and choose Add image to Contexo to create the General folder."
                : "No folders yet."}
          </p>
        ) : (
          <div
            className={
              view === "grid"
                ? "mt-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-3"
                : "mt-5 flex flex-col gap-3"
            }
          >
            {displayFolders.map((folder) => {
              const href =
                folder.kind === "source"
                  ? `/categories/${categoryId}/sources/${folder.id}`
                  : `/categories/${categoryId}/folders/${folder.id}`;
              return (
                <Link
                  key={folder.id}
                  href={href}
                  className="rounded-[20px] border border-border px-5 py-4 text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
                >
                  <FolderGlyph />
                  <p className="text-sm font-semibold text-foreground">{folder.name}</p>
                  <p className="mt-1 text-xs text-muted">
                    {folder.itemCount} {folder.itemCount === 1 ? "item" : "items"}
                    {folder.kind === "source" ? " · system" : ""}
                  </p>
                </Link>
              );
            })}
          </div>
        )}
      </section>

      {status ? <p className="text-sm text-muted">{status}</p> : null}
      {busy ? <p className="text-xs text-muted">Working…</p> : null}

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
          <div className="relative z-10 w-full max-w-md rounded-[24px] border border-border bg-surface p-6 shadow-[0_20px_60px_rgba(0,0,0,0.12)]">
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
              {!allowsUploads ? (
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
                  className="rounded-full bg-[#E6E0FB] px-4 py-2.5 text-sm font-semibold text-foreground disabled:opacity-60"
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
