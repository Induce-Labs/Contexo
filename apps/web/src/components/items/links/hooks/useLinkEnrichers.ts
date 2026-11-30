"use client";

import { useEffect, useState } from "react";

import type { ItemResponse } from "@/lib/api";
import { getLinkThumbnail } from "@/lib/item-fields";

import {
  instagramProfileHandleFromItem,
  isXAvatarUrl,
  reelShortcode,
  reelTitleNeedsLookup,
  xProfilePreview,
} from "../link-preview";

export function useLinkEnrichers(
  items: ItemResponse[],
  onError: (message: string) => void,
) {
  const [reelCaptions, setReelCaptions] = useState<Record<string, string>>({});
  const [profilePhotos, setProfilePhotos] = useState<Record<string, string>>({});
  const [xAvatars, setXAvatars] = useState<Record<string, string>>({});
  const [brokenCovers, setBrokenCovers] = useState<Record<string, true>>({});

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
      if (cancelled) return;
      if (Object.keys(found).length > 0) {
        setReelCaptions((current) => ({ ...current, ...found }));
      }
      if (failures.length > 0) {
        onError(failures[0]);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [items, onError]);

  useEffect(() => {
    const pending = items.flatMap((item) => {
      const handle = instagramProfileHandleFromItem(item);
      if (!handle) {
        return [];
      }
      if (getLinkThumbnail(item)) {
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
            if (body.photo && /^https:\/\//i.test(body.photo)) {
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
      if (cancelled) return;
      if (Object.keys(found).length > 0) {
        setProfilePhotos((current) => ({ ...current, ...found }));
      }
      if (failures.length > 0) {
        onError(failures[0]);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [items, onError]);

  useEffect(() => {
    const pending = items.flatMap((item) => {
      const preview = xProfilePreview(item);
      if (!preview) {
        return [];
      }
      const stored = getLinkThumbnail(item);
      if (stored && isXAvatarUrl(stored)) {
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
      if (cancelled) return;
      if (Object.keys(found).length > 0) {
        setXAvatars((current) => ({ ...current, ...found }));
      }
      if (failures.length > 0) {
        onError(failures[0]);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [items, onError]);

  function markCoverBroken(itemId: string) {
    setBrokenCovers((current) => ({ ...current, [itemId]: true }));
  }

  return {
    reelCaptions,
    profilePhotos,
    xAvatars,
    brokenCovers,
    markCoverBroken,
  };
}
