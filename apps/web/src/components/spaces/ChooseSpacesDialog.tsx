"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { addFolderToSpace, addItemsToSpace, fetchSpaces, type SpaceResponse } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";

/** Adds either one saved item or one whole imported folder to a Space. */
export function ChooseSpacesDialog({ itemId, folderId, onClose, onAdded }: { itemId?: string; folderId?: string; onClose: () => void; onAdded: (message: string) => void }) {
  const root = useRef<HTMLDivElement>(null);
  const [spaces, setSpaces] = useState<SpaceResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    void getAccessJwt().then(token => fetchSpaces(token, { reuse: true })).then(result => { if (active) setSpaces(result.items); }).catch(e => { if (active) setError(e instanceof Error ? e.message : "Could not load Collections."); }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);
  useEffect(() => { function key(event: KeyboardEvent) { if (event.key === "Escape" && !busy) onClose(); } window.addEventListener("keydown", key); return () => window.removeEventListener("keydown", key); }, [onClose, busy]);
  useEffect(() => { function outside(event: MouseEvent) { if (!busy && !root.current?.contains(event.target as Node)) onClose(); } document.addEventListener("mousedown", outside); return () => document.removeEventListener("mousedown", outside); }, [onClose, busy]);
  async function add(spaceId: string) {
    setBusy(true); setError("");
    try { const token = await getAccessJwt(); if (folderId) await addFolderToSpace(token, spaceId, folderId); else if (itemId) await addItemsToSpace(token, spaceId, [itemId]); onAdded(folderId ? "Folder added to Collection." : "Added to Collection."); onClose(); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not add item to Collections."); }
    finally { setBusy(false); }
  }
  return <div ref={root} role="dialog" aria-label="Choose Collections" className="absolute left-2 top-2 z-40 w-64 max-w-[calc(100%-1rem)] rounded-2xl border border-border bg-surface p-3 shadow-[0_12px_32px_rgba(0,0,0,0.2)]" onClick={event => event.stopPropagation()} onContextMenu={event => event.stopPropagation()}>
    <div className="flex items-center justify-between gap-2"><h2 className="text-sm font-semibold">Choose Collections</h2><button type="button" onClick={onClose} disabled={busy} aria-label="Close" className="rounded-full px-2 text-lg text-muted">×</button></div>
    <div className="mt-2 max-h-48 space-y-1 overflow-y-auto">{loading ? <p className="px-2 py-2 text-xs text-muted">Loading Collections…</p> : spaces.length ? spaces.map(space => <button key={space.id} type="button" disabled={busy} onClick={() => void add(space.id)} className="flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left text-sm hover:bg-accent-soft disabled:opacity-50"><span aria-hidden="true" className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-current text-base">+</span><span className="truncate">{space.name}</span></button>) : !error && <p className="px-2 py-2 text-xs text-muted">No Collections yet. <Link href="/spaces" className="underline">Create a collection</Link> first.</p>}</div>
    {error && <p role="alert" className="mt-2 text-xs text-red-600">{error}</p>}
  </div>;
}
