"use client";

import { useEffect, useState } from "react";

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

function filenameFromUrl(url: string, fallback: string): string {
  try {
    const pathname = new URL(url).pathname;
    const last = pathname.split("/").filter(Boolean).pop();
    if (last && /\.[a-z0-9]{2,5}$/i.test(last)) {
      return decodeURIComponent(last);
    }
  } catch {
    // Fall through to title-based name.
  }
  const safe = fallback.replace(/[^\w.\-]+/g, "_").slice(0, 80);
  return safe || "image";
}

function youtubePreview(item: ItemResponse): { title: string; thumbnail: string | null } | null {
  if (item.content_type !== "link" || item.source_section !== "youtube") {
    return null;
  }
  const rawTitle = item.title?.trim() ?? "";
  const title =
    !rawTitle || /^https?:\/\//i.test(rawTitle) || /^youtube$/i.test(rawTitle)
      ? "YouTube video"
      : rawTitle;
  const rawThumb = item.extracted_text?.trim() ?? "";
  const thumbnail = /^https:\/\/(i\.ytimg\.com|img\.youtube\.com)\//i.test(rawThumb) ? rawThumb : null;
  return { title, thumbnail };
}

function profilePreview(item: ItemResponse): { username: string; photo: string | null } | null {
  if (item.content_type !== "link" || item.source_section !== "x" || !item.source_url) {
    return null;
  }
  try {
    const match = new URL(item.source_url).pathname.match(/^\/([A-Za-z0-9_]+)\/?$/);
    if (!match) return null;
    const raw = item.extracted_text?.trim() ?? "";
    const photo = /^https:\/\/.+/i.test(raw) ? raw : null;
    return { username: `@${match[1]}`, photo };
  } catch {
    return null;
  }
}

function formatBadgeFromUrl(url: string): string | null {
  try {
    const pathname = new URL(url).pathname;
    const ext = pathname.split(".").pop()?.toLowerCase();
    if (!ext || ext.length > 4) return null;
    if (["jpg", "jpeg", "png", "gif", "webp", "avif", "svg"].includes(ext)) {
      return ext === "jpeg" ? "JPG" : ext.toUpperCase();
    }
  } catch {
    return null;
  }
  return null;
}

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
    if (!item.source_url) {
      setStatus("This item has no source URL to download.");
      return;
    }
    setDownloadingId(item.id);
    setStatus("");
    const filename = filenameFromUrl(item.source_url, item.title || "image");
    try {
      await downloadOriginalImage(item.source_url, filename);
    } catch (error) {
      window.open(item.source_url, "_blank", "noopener,noreferrer");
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
        <ul className="mt-5 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {items.map((item) => {
            const fullText =
              item.content_type === "text" && item.extracted_text?.trim()
                ? item.extracted_text.trim()
                : null;
            const youtube = youtubePreview(item);
            const profile = profilePreview(item);
            const imageUrl =
              item.content_type === "image" && item.source_url ? item.source_url : null;
            const badge = imageUrl ? formatBadgeFromUrl(imageUrl) : null;

            if (youtube) {
              return (
                <li key={item.id} className="min-w-0">
                  <button
                    type="button"
                    onClick={() => openItem(item)}
                    className="flex w-full flex-col overflow-hidden rounded-xl border border-border bg-surface text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
                  >
                    {youtube.thumbnail ? (
                      // eslint-disable-next-line @next/next/no-img-element -- remote YouTube thumbnail URL stored at save time
                      <img
                        src={youtube.thumbnail}
                        alt={youtube.title}
                        className="aspect-video w-full object-cover"
                        loading="lazy"
                        referrerPolicy="no-referrer"
                      />
                    ) : (
                      <div className="flex aspect-video w-full items-center justify-center bg-[#ececec] text-sm font-semibold text-foreground">
                        YouTube
                      </div>
                    )}
                    <p className="truncate px-3 py-2 text-sm font-semibold text-foreground">{youtube.title}</p>
                  </button>
                </li>
              );
            }

            if (profile) {
              return (
                <li key={item.id} className="min-w-0">
                  <button
                    type="button"
                    onClick={() => openItem(item)}
                    className="flex w-full flex-col overflow-hidden rounded-xl border border-border bg-surface p-3 text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
                  >
                    {profile.photo ? (
                      // eslint-disable-next-line @next/next/no-img-element -- remote profile photo URL stored at save time
                      <img
                        src={profile.photo}
                        alt={profile.username}
                        className="aspect-square w-full rounded-xl object-cover"
                        loading="lazy"
                        referrerPolicy="no-referrer"
                      />
                    ) : (
                      <div className="flex aspect-square w-full items-center justify-center rounded-xl bg-[#ececec] text-2xl font-semibold text-foreground">
                        {profile.username.replace(/^@/, "").slice(0, 1).toUpperCase()}
                      </div>
                    )}
                    <p className="mt-2 truncate text-sm font-semibold text-foreground">
                      {profile.username}
                    </p>
                  </button>
                </li>
              );
            }

            if (imageUrl) {
              return (
                <li key={item.id} className="min-w-0">
                  <article
                    className="group relative overflow-hidden rounded-xl bg-[#ececec]"
                    style={{ aspectRatio: "4 / 3" }}
                  >
                    <button
                      type="button"
                      onClick={() => openItem(item)}
                      className="absolute inset-0 block h-full w-full text-left"
                    >
                      {/* eslint-disable-next-line @next/next/no-img-element -- remote saved URLs; no Next Image domain allowlist */}
                      <img
                        src={imageUrl}
                        alt={item.title || "Saved image"}
                        className="h-full w-full object-cover"
                        loading="lazy"
                        referrerPolicy="no-referrer"
                      />
                      <div
                        className="pointer-events-none absolute inset-x-0 bottom-0 h-1/2 bg-gradient-to-t from-black/65 to-transparent"
                        aria-hidden={true}
                      />
                      {badge ? (
                        <span className="absolute left-2.5 top-2.5 rounded-md bg-black/45 px-1.5 py-0.5 text-[10px] font-semibold tracking-wide text-white">
                          {badge}
                        </span>
                      ) : null}
                      <div className="absolute inset-x-0 bottom-0 p-3 pr-16">
                        <p className="truncate text-sm font-semibold text-white">
                          {item.title || "Untitled"}
                        </p>
                        <p className="mt-0.5 truncate text-xs text-white/75">
                          {item.source_domain || item.content_type}
                        </p>
                      </div>
                    </button>
                    <button
                      type="button"
                      className="absolute bottom-2.5 right-2.5 z-10 rounded-md bg-black/45 px-2 py-1 text-[10px] font-semibold text-white transition-colors hover:bg-black/60 disabled:opacity-60"
                      disabled={downloadingId === item.id}
                      onClick={() => void onDownloadImage(item)}
                    >
                      {downloadingId === item.id ? "…" : "Download"}
                    </button>
                  </article>
                </li>
              );
            }

            return (
              <li key={item.id} className="min-w-0">
                <button
                  type="button"
                  onClick={() => openItem(item)}
                  className="flex w-full flex-col overflow-hidden rounded-xl border border-border bg-surface text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
                >
                  {fullText ? (
                    <div className="flex aspect-video w-full flex-col justify-between bg-[#ececec] p-3">
                      <p className="line-clamp-4 whitespace-pre-wrap break-words text-sm leading-relaxed text-foreground">
                        {fullText}
                      </p>
                    </div>
                  ) : (
                    <div className="flex aspect-video w-full items-center justify-center bg-[#ececec] px-3 text-center text-sm font-semibold text-foreground">
                      {item.source_domain || "Link"}
                    </div>
                  )}
                  <p className="truncate px-3 py-2 text-sm font-semibold text-foreground">
                    {fullText ? item.title || "Text" : item.title || item.source_domain || "Untitled"}
                  </p>
                </button>
              </li>
            );
          })}
        </ul>
      ) : null}
    </section>
  );
}
