"use client";

import { useEffect, useState } from "react";

import type { ItemResponse } from "@/lib/api";
import { getLinkThumbnail } from "@/lib/item-fields";

import {
  instagramProfileHandleFromItem,
  isXAvatarUrl,
  linkedInProfileFromItem,
  looksLikeLinkedInProfilePic,
  reelCoverNeedsLookup,
  reelShortcode,
  reelTitleNeedsLookup,
  xProfilePreview,
} from "../link-preview";

export function useLinkEnrichers(
  items: ItemResponse[],
  onError: (message: string) => void,
) {
  const [reelCaptions, setReelCaptions] = useState<Record<string, string>>({});
  const [reelCovers, setReelCovers] = useState<Record<string, string>>({});
  const [profilePhotos, setProfilePhotos] = useState<Record<string, string>>({});
  const [linkedInPhotos, setLinkedInPhotos] = useState<Record<string, string>>({});
  const [xAvatars, setXAvatars] = useState<Record<string, string>>({});
  const [brokenCovers, setBrokenCovers] = useState<Record<string, true>>({});
  const [badProfileThumbs, setBadProfileThumbs] = useState<Record<string, true>>({});
  const [reelLookupDone, setReelLookupDone] = useState<Record<string, true>>({});
  const [igProfileLookupDone, setIgProfileLookupDone] = useState<Record<string, true>>({});
  const [liProfileLookupDone, setLiProfileLookupDone] = useState<Record<string, true>>({});

  useEffect(() => {
    const pending = items.flatMap((item) => {
      const needsTitle = reelTitleNeedsLookup(item) && !reelCaptions[item.id];
      const needsCover =
        (reelCoverNeedsLookup(item) || Boolean(brokenCovers[item.id])) &&
        !reelCovers[item.id] &&
        !reelLookupDone[item.id];
      if ((!needsTitle && !needsCover) || !item.source_url) {
        return [];
      }
      const code = reelShortcode(item.source_url);
      return code ? [{ id: item.id, code, needsTitle, needsCover }] : [];
    });
    if (pending.length === 0) {
      return;
    }

    let cancelled = false;
    void (async () => {
      const titles: Record<string, string> = {};
      const covers: Record<string, string> = {};
      const attempted: Record<string, true> = {};
      const failures: string[] = [];
      await Promise.all(
        pending.map(async ({ id, code, needsTitle, needsCover }) => {
          attempted[id] = true;
          try {
            const response = await fetch(`/api/instagram-reel-title?code=${encodeURIComponent(code)}`);
            const body = (await response.json()) as {
              title?: string;
              thumbnail_url?: string | null;
              error?: { message?: string };
            };
            if (!response.ok) {
              failures.push(
                body.error?.message ||
                  `Instagram reel lookup failed for ${code} with status ${response.status}.`,
              );
              return;
            }
            if (needsTitle && body.title) {
              titles[id] = body.title;
            }
            if (needsCover && body.thumbnail_url && /^https:\/\//i.test(body.thumbnail_url)) {
              covers[id] = body.thumbnail_url;
            }
            if (needsTitle && !body.title) {
              failures.push(`Instagram reel title lookup failed for ${code}.`);
            }
          } catch (error) {
            failures.push(
              error instanceof Error
                ? error.message
                : `Instagram reel lookup failed for ${code}.`,
            );
          }
        }),
      );
      if (cancelled) return;
      if (Object.keys(titles).length > 0) {
        setReelCaptions((current) => ({ ...current, ...titles }));
      }
      if (Object.keys(covers).length > 0) {
        setReelCovers((current) => ({ ...current, ...covers }));
        setBrokenCovers((current) => {
          const next = { ...current };
          for (const id of Object.keys(covers)) {
            delete next[id];
          }
          return next;
        });
      }
      setReelLookupDone((current) => ({ ...current, ...attempted }));
      if (failures.length > 0) {
        onError(failures[0]);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [items, onError, brokenCovers, reelCaptions, reelCovers, reelLookupDone]);

  useEffect(() => {
    const pending = items.flatMap((item) => {
      const handle = instagramProfileHandleFromItem(item);
      if (!handle) {
        return [];
      }
      if (profilePhotos[item.id] || igProfileLookupDone[item.id]) {
        return [];
      }
      const stored = getLinkThumbnail(item);
      const looksBad = Boolean(badProfileThumbs[item.id]);
      if (stored && !looksBad) {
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
      const attempted: Record<string, true> = {};
      const failures: string[] = [];
      await Promise.all(
        pending.map(async ({ id, handle }) => {
          attempted[id] = true;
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
      setIgProfileLookupDone((current) => ({ ...current, ...attempted }));
      if (failures.length > 0) {
        onError(failures[0]);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [items, onError, badProfileThumbs, profilePhotos, igProfileLookupDone]);

  useEffect(() => {
    const pending = items.flatMap((item) => {
      const profile = linkedInProfileFromItem(item);
      if (!profile) {
        return [];
      }
      if (linkedInPhotos[item.id] || liProfileLookupDone[item.id]) {
        return [];
      }
      const stored = getLinkThumbnail(item);
      if (stored && looksLikeLinkedInProfilePic(stored)) {
        return [];
      }
      return [{ id: item.id, slug: profile.slug }];
    });
    if (pending.length === 0) {
      return;
    }

    let cancelled = false;
    void (async () => {
      const found: Record<string, string> = {};
      const attempted: Record<string, true> = {};
      await Promise.all(
        pending.map(async ({ id, slug }) => {
          attempted[id] = true;
          try {
            const response = await fetch(
              `/api/linkedin-profile?slug=${encodeURIComponent(slug)}`,
            );
            const body = (await response.json()) as {
              photo?: string | null;
              error?: { message?: string };
            };
            if (!response.ok) {
              // LinkedIn often blocks anonymous lookups. Never print that on the folder.
              console.warn(
                JSON.stringify({
                  event: "linkedin_profile_lookup_failed",
                  slug,
                  status: response.status,
                  message: body.error?.message ?? null,
                }),
              );
              return;
            }
            if (body.photo && /^https:\/\//i.test(body.photo) && looksLikeLinkedInProfilePic(body.photo)) {
              found[id] = body.photo;
            }
          } catch (error) {
            console.warn(
              JSON.stringify({
                event: "linkedin_profile_lookup_failed",
                slug,
                message: error instanceof Error ? error.message : "LinkedIn profile lookup failed.",
              }),
            );
          }
        }),
      );
      if (cancelled) return;
      if (Object.keys(found).length > 0) {
        setLinkedInPhotos((current) => ({ ...current, ...found }));
      }
      setLiProfileLookupDone((current) => ({ ...current, ...attempted }));
    })();

    return () => {
      cancelled = true;
    };
  }, [items, linkedInPhotos, liProfileLookupDone]);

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
    setReelCovers((current) => {
      const next = { ...current };
      delete next[itemId];
      return next;
    });
    setReelLookupDone((current) => {
      const next = { ...current };
      delete next[itemId];
      return next;
    });
  }

  function markProfileThumbBad(itemId: string) {
    setBadProfileThumbs((current) => ({ ...current, [itemId]: true }));
    setIgProfileLookupDone((current) => {
      const next = { ...current };
      delete next[itemId];
      return next;
    });
  }

  return {
    reelCaptions,
    reelCovers,
    profilePhotos,
    linkedInPhotos,
    xAvatars,
    brokenCovers,
    markCoverBroken,
    markProfileThumbBad,
  };
}
