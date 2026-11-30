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

function isHttpsImageUrl(value: string): boolean {
  return /^https:\/\/.+/i.test(value);
}

/** Instagram CDN blocks hotlinking from the dashboard. Load those URLs via our proxy. */
function displayImageSrc(url: string): string {
  try {
    const host = new URL(url).hostname.toLowerCase();
    const instagramCdn =
      host === "cdninstagram.com" ||
      host.endsWith(".cdninstagram.com") ||
      host === "fbcdn.net" ||
      host.endsWith(".fbcdn.net") ||
      host.endsWith(".instagram.com");
    if (instagramCdn) {
      return `/api/image-proxy?url=${encodeURIComponent(url)}`;
    }
  } catch {
    return url;
  }
  return url;
}

/**
 * Fixed 16:9 frame. An Instagram CDN file is often 1000px+ tall; putting that
 * <img> in normal flow stretches the card and pushes the title off screen.
 */
function LinkMediaFrame({
  src,
  alt,
  badge,
  fallback,
  onError,
}: {
  src: string | null;
  alt: string;
  badge?: string | null;
  fallback: string;
  onError?: () => void;
}) {
  return (
    <div className="relative aspect-video w-full overflow-hidden bg-[#ececec]">
      {src ? (
        // eslint-disable-next-line @next/next/no-img-element -- remote preview URL stored at save time
        <img
          src={displayImageSrc(src)}
          alt={alt}
          className="absolute inset-0 h-full w-full object-cover"
          loading="lazy"
          referrerPolicy="no-referrer"
          onError={onError}
        />
      ) : (
        <div className="absolute inset-0 flex items-center justify-center px-3 text-center text-sm font-semibold text-foreground">
          {fallback}
        </div>
      )}
      {badge ? (
        <span className="absolute left-2.5 top-2.5 rounded-md bg-black/45 px-1.5 py-0.5 text-[10px] font-semibold tracking-wide text-white">
          {badge}
        </span>
      ) : null}
    </div>
  );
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
  // Watch thumbs (ytimg) plus channel/playlist avatars (googleusercontent / yt3).
  const thumbnail = isHttpsImageUrl(rawThumb) ? rawThumb : null;
  return { title, thumbnail };
}

function isXAvatarUrl(value: string): boolean {
  try {
    const url = new URL(value);
    const host = url.hostname.toLowerCase();
    return (
      (host === "pbs.twimg.com" || host.endsWith(".twimg.com")) &&
      url.pathname.includes("/profile_images/")
    );
  } catch {
    return false;
  }
}

function profilePreview(item: ItemResponse): { username: string; photo: string | null } | null {
  if (item.content_type !== "link" || item.source_section !== "x" || !item.source_url) {
    return null;
  }
  try {
    const match = new URL(item.source_url).pathname.match(/^\/([A-Za-z0-9_]+)\/?$/);
    if (!match) return null;
    const raw = item.extracted_text?.trim() ?? "";
    const photo = isHttpsImageUrl(raw) && isXAvatarUrl(raw) ? raw : null;
    return { username: `@${match[1]}`, photo };
  } catch {
    return null;
  }
}

/** Generic link card when extracted_text holds a preview image URL (Websites, LinkedIn, IG, etc.). */
function linkPreview(item: ItemResponse): { title: string; thumbnail: string } | null {
  if (item.content_type !== "link") {
    return null;
  }
  const rawThumb = item.extracted_text?.trim() ?? "";
  if (!isHttpsImageUrl(rawThumb)) {
    return null;
  }
  const rawTitle = item.title?.trim() ?? "";
  const title =
    !rawTitle || /^https?:\/\//i.test(rawTitle) ? item.source_domain || "Link" : rawTitle;
  return { title, thumbnail: rawThumb };
}

function reelShortcode(sourceUrl: string): string | null {
  try {
    const match = new URL(sourceUrl).pathname.match(/\/(?:reel|reels)\/([A-Za-z0-9_-]+)/i);
    return match?.[1] ?? null;
  } catch {
    return null;
  }
}

/** Reel cards with no stored cover still have a public media image for that shortcode. */
function instagramReelCover(item: ItemResponse): string | null {
  if (instagramMediaBadge(item) !== "Reel" || !item.source_url) {
    return null;
  }
  const stored = item.extracted_text?.trim() ?? "";
  if (isHttpsImageUrl(stored)) {
    return stored;
  }
  const code = reelShortcode(item.source_url);
  if (!code) {
    return null;
  }
  return `https://www.instagram.com/p/${code}/media/?size=l`;
}

function reelTitleNeedsLookup(item: ItemResponse): boolean {
  if (instagramMediaBadge(item) !== "Reel" || !item.source_url) {
    return false;
  }
  const raw = item.title?.trim() ?? "";
  return (
    !raw ||
    raw === "Reel" ||
    /^https?:\/\//i.test(raw) ||
    /^(?:\(\d+\)\s*)?instagram$/i.test(raw)
  );
}

function instagramReelTitle(item: ItemResponse): string | null {
  if (instagramMediaBadge(item) !== "Reel") {
    return null;
  }
  const raw = item.title?.trim() ?? "";
  if (!raw || raw === "Reel" || /^https?:\/\//i.test(raw) || /^(?:\(\d+\)\s*)?instagram$/i.test(raw)) {
    return "Reel";
  }
  return raw;
}

function instagramProfileHandleFromItem(item: ItemResponse): string | null {
  if (item.content_type !== "link" || item.source_section !== "instagram" || !item.source_url) {
    return null;
  }
  try {
    const parts = new URL(item.source_url).pathname.split("/").filter(Boolean);
    if (parts.length !== 1) {
      return null;
    }
    const handle = parts[0];
    if (!/^(?!.*\.\.)(?!\.)(?!.*\.$)[A-Za-z0-9._]{1,30}$/.test(handle)) {
      return null;
    }
    const reserved = new Set([
      "p",
      "reel",
      "reels",
      "stories",
      "explore",
      "accounts",
      "direct",
      "about",
      "legal",
      "developer",
      "directory",
      "web",
    ]);
    if (reserved.has(handle.toLowerCase())) {
      return null;
    }
    return handle;
  } catch {
    return null;
  }
}

function instagramMediaBadge(item: ItemResponse): "Reel" | "Post" | null {
  if (item.content_type !== "link" || item.source_section !== "instagram" || !item.source_url) {
    return null;
  }
  try {
    const path = new URL(item.source_url).pathname;
    if (/^\/(reel|reels)\//i.test(path)) {
      return "Reel";
    }
    if (/^\/p\//i.test(path)) {
      return "Post";
    }
  } catch {
    return null;
  }
  return null;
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
  const [brokenCovers, setBrokenCovers] = useState<Record<string, true>>({});
  const [reelCaptions, setReelCaptions] = useState<Record<string, string>>({});
  const [profilePhotos, setProfilePhotos] = useState<Record<string, string>>({});
  const [xAvatars, setXAvatars] = useState<Record<string, string>>({});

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

  useEffect(() => {
    const pending = items.flatMap((item) => {
      if (!reelTitleNeedsLookup(item) || !item.source_url) {
        return [];
      }
      const code = reelShortcode(item.source_url);
      return code ? [{ id: item.id, code }] : [];
    });
    if (pending.length === 0) {
      return;
    }

    let cancelled = false;
    void (async () => {
      const found: Record<string, string> = {};
      const failures: string[] = [];
      await Promise.all(
        pending.map(async ({ id, code }) => {
          try {
            const response = await fetch(`/api/instagram-reel-title?code=${encodeURIComponent(code)}`);
            const body = (await response.json()) as {
              title?: string;
              error?: { message?: string };
            };
            if (!response.ok || !body.title) {
              failures.push(
                body.error?.message ||
                  `Instagram reel title lookup failed for ${code} with status ${response.status}.`,
              );
              return;
            }
            found[id] = body.title;
          } catch (error) {
            failures.push(
              error instanceof Error
                ? error.message
                : `Instagram reel title lookup failed for ${code}.`,
            );
          }
        }),
      );
      if (cancelled) {
        return;
      }
      if (Object.keys(found).length > 0) {
        setReelCaptions((current) => ({ ...current, ...found }));
      }
      if (failures.length > 0) {
        setStatus(failures[0]);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [items]);

  useEffect(() => {
    const pending = items.flatMap((item) => {
      const handle = instagramProfileHandleFromItem(item);
      if (!handle) {
        return [];
      }
      const stored = item.extracted_text?.trim() ?? "";
      if (isHttpsImageUrl(stored)) {
        return [];
      }
      return [{ id: item.id, handle }];
    });
    if (pending.length === 0) {
      return;
    }

    let cancelled = false;
    void (async () => {
      const found: Record<string, string> = {};
      const failures: string[] = [];
      await Promise.all(
        pending.map(async ({ id, handle }) => {
          try {
            const response = await fetch(
              `/api/instagram-profile?handle=${encodeURIComponent(handle)}`,
            );
            const body = (await response.json()) as {
              photo?: string | null;
              error?: { message?: string };
            };
            if (!response.ok) {
              failures.push(
                body.error?.message ||
                  `Instagram profile lookup failed for @${handle} with status ${response.status}.`,
              );
              return;
            }
            if (body.photo && isHttpsImageUrl(body.photo)) {
              found[id] = body.photo;
            }
          } catch (error) {
            failures.push(
              error instanceof Error
                ? error.message
                : `Instagram profile lookup failed for @${handle}.`,
            );
          }
        }),
      );
      if (cancelled) {
        return;
      }
      if (Object.keys(found).length > 0) {
        setProfilePhotos((current) => ({ ...current, ...found }));
      }
      if (failures.length > 0) {
        setStatus(failures[0]);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [items]);

  useEffect(() => {
    const pending = items.flatMap((item) => {
      const preview = profilePreview(item);
      if (!preview) {
        return [];
      }
      const stored = item.extracted_text?.trim() ?? "";
      if (isHttpsImageUrl(stored) && isXAvatarUrl(stored)) {
        return [];
      }
      return [{ id: item.id, handle: preview.username.replace(/^@/, "") }];
    });
    if (pending.length === 0) {
      return;
    }

    let cancelled = false;
    void (async () => {
      const found: Record<string, string> = {};
      const failures: string[] = [];
      await Promise.all(
        pending.map(async ({ id, handle }) => {
          try {
            const response = await fetch(`/api/x-profile?handle=${encodeURIComponent(handle)}`);
            const body = (await response.json()) as {
              photo?: string;
              error?: { message?: string };
            };
            if (!response.ok || !body.photo || !isXAvatarUrl(body.photo)) {
              failures.push(
                body.error?.message ||
                  `X profile photo lookup failed for @${handle} with status ${response.status}.`,
              );
              return;
            }
            found[id] = body.photo;
          } catch (error) {
            failures.push(
              error instanceof Error ? error.message : `X profile photo lookup failed for @${handle}.`,
            );
          }
        }),
      );
      if (cancelled) {
        return;
      }
      if (Object.keys(found).length > 0) {
        setXAvatars((current) => ({ ...current, ...found }));
      }
      if (failures.length > 0) {
        setStatus(failures[0]);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [items]);

  function openItem(item: ItemResponse) {
    if (!item.source_url) {
      setStatus("This item has no source URL to open.");
      return;
    }
    window.open(item.source_url, "_blank", "noopener,noreferrer");
  }

  async function onDownloadImage(item: ItemResponse) {
    const fileUrl =
      item.content_type === "image" &&
      item.extracted_text &&
      /^https:\/\/.+/i.test(item.extracted_text.trim())
        ? item.extracted_text.trim()
        : item.source_url;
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
          {items.map((item) => {
            const fullText =
              item.content_type === "text" && item.extracted_text?.trim()
                ? item.extracted_text.trim()
                : null;
            const youtube = youtubePreview(item);
            const profile = profilePreview(item);
            const preview = !youtube && !profile ? linkPreview(item) : null;
            const igBadge = instagramMediaBadge(item);
            const reelTitle = instagramReelTitle(item);
            const reelCaption = reelTitle ? reelCaptions[item.id] || reelTitle : null;
            const igHandle = instagramProfileHandleFromItem(item);
            const imageFile =
              item.content_type === "image" &&
              item.extracted_text &&
              isHttpsImageUrl(item.extracted_text.trim())
                ? item.extracted_text.trim()
                : null;
            const imageUrl =
              imageFile ||
              (item.content_type === "image" &&
              item.source_url &&
              isHttpsImageUrl(item.source_url) &&
              !/instagram\.com\/p\//i.test(item.source_url)
                ? item.source_url
                : null);
            const badge = imageUrl ? formatBadgeFromUrl(imageUrl) : null;

            if (reelCaption) {
              const cover = brokenCovers[item.id] ? null : instagramReelCover(item);
              return (
                <li key={item.id} className="min-w-0">
                  <button
                    type="button"
                    onClick={() => openItem(item)}
                    className="flex w-full flex-col overflow-hidden rounded-xl border border-border bg-surface text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
                  >
                    <LinkMediaFrame
                      src={cover}
                      alt={reelCaption}
                      badge="Reel"
                      fallback="Reel"
                      onError={
                        cover
                          ? () => setBrokenCovers((current) => ({ ...current, [item.id]: true }))
                          : undefined
                      }
                    />
                    <p className="line-clamp-3 break-words px-3 py-2 text-sm font-semibold text-foreground">
                      {reelCaption}
                    </p>
                  </button>
                </li>
              );
            }

            if (igHandle) {
              const storedPhoto = item.extracted_text?.trim() ?? "";
              const photo = isHttpsImageUrl(storedPhoto) ? storedPhoto : profilePhotos[item.id] || null;
              const username = `@${igHandle}`;
              return (
                <li key={item.id} className="min-w-0">
                  <button
                    type="button"
                    onClick={() => openItem(item)}
                    className="flex w-full flex-col overflow-hidden rounded-xl border border-border bg-surface p-3 text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
                  >
                    <div className="relative aspect-square w-full overflow-hidden rounded-xl bg-[#ececec]">
                      {photo ? (
                        // eslint-disable-next-line @next/next/no-img-element -- Instagram profile photo, proxied when it is a CDN URL
                        <img
                          src={displayImageSrc(photo)}
                          alt={username}
                          className="absolute inset-0 h-full w-full object-cover"
                          loading="lazy"
                          referrerPolicy="no-referrer"
                        />
                      ) : (
                        <div className="absolute inset-0 flex items-center justify-center text-2xl font-semibold text-foreground">
                          {igHandle.slice(0, 1).toUpperCase()}
                        </div>
                      )}
                    </div>
                    <p className="mt-2 truncate text-sm font-semibold text-foreground">{username}</p>
                  </button>
                </li>
              );
            }

            if (youtube) {
              return (
                <li key={item.id} className="min-w-0">
                  <button
                    type="button"
                    onClick={() => openItem(item)}
                    className="flex w-full flex-col overflow-hidden rounded-xl border border-border bg-surface text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
                  >
                    <LinkMediaFrame
                      src={youtube.thumbnail}
                      alt={youtube.title}
                      fallback="YouTube"
                    />
                    <p className="line-clamp-2 break-words px-3 py-2 text-sm font-semibold text-foreground">
                      {youtube.title}
                    </p>
                  </button>
                </li>
              );
            }

            if (profile) {
              const photo = profile.photo || xAvatars[item.id] || null;
              return (
                <li key={item.id} className="min-w-0">
                  <button
                    type="button"
                    onClick={() => openItem(item)}
                    className="flex w-full flex-col overflow-hidden rounded-xl border border-border bg-surface p-3 text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
                  >
                    <div className="relative aspect-square w-full overflow-hidden rounded-xl bg-[#ececec]">
                      {photo ? (
                        // eslint-disable-next-line @next/next/no-img-element -- X profile photo from pbs.twimg.com
                        <img
                          src={photo}
                          alt={profile.username}
                          className="absolute inset-0 h-full w-full object-cover"
                          loading="lazy"
                          referrerPolicy="no-referrer"
                        />
                      ) : (
                        <div className="absolute inset-0 flex items-center justify-center text-2xl font-semibold text-foreground">
                          {profile.username.replace(/^@/, "").slice(0, 1).toUpperCase()}
                        </div>
                      )}
                    </div>
                    <p className="mt-2 truncate text-sm font-semibold text-foreground">
                      {profile.username}
                    </p>
                  </button>
                </li>
              );
            }

            if (preview) {
              return (
                <li key={item.id} className="min-w-0">
                  <button
                    type="button"
                    onClick={() => openItem(item)}
                    className="relative flex w-full flex-col overflow-hidden rounded-xl border border-border bg-surface text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
                  >
                    <LinkMediaFrame
                      src={preview.thumbnail}
                      alt={preview.title}
                      badge={igBadge}
                      fallback={preview.title}
                    />
                    <p className="line-clamp-2 break-words px-3 py-2 text-sm font-semibold text-foreground">
                      {preview.title}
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
                        src={displayImageSrc(imageUrl)}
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
                  className="relative flex w-full flex-col overflow-hidden rounded-xl border border-border bg-surface text-left transition-colors hover:border-foreground/20 hover:bg-accent-soft/40"
                >
                  {fullText ? (
                    <div className="flex aspect-video w-full flex-col justify-between overflow-hidden bg-[#ececec] p-3">
                      <p className="line-clamp-4 whitespace-pre-wrap break-words text-sm leading-relaxed text-foreground">
                        {fullText}
                      </p>
                    </div>
                  ) : (
                    <LinkMediaFrame
                      src={null}
                      alt={item.title || item.source_domain || "Link"}
                      badge={igBadge}
                      fallback={igBadge || item.source_domain || "Link"}
                    />
                  )}
                  <p className="line-clamp-2 break-words px-3 py-2 text-sm font-semibold text-foreground">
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
