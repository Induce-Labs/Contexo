"use client";

import { useState } from "react";
import { apiGet, apiPost } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";

type Item = { id: string; name: string; is_folder: boolean };
type Page = { items: Item[]; next_page_token: string | null };
type Result = { imported: number; skipped: number; failed: { id: string; reason: string }[] };

export function OneDriveFiles() {
  const [items, setItems] = useState<Item[] | null>(null);
  const [path, setPath] = useState<{ id: string | null; name: string }[]>([{ id: null, name: "OneDrive" }]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [selected, setSelected] = useState<Item[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  async function load(folderId: string | null, next?: string, newPath?: typeof path) {
    setBusy(true); setMessage("");
    try {
      const query = new URLSearchParams();
      if (folderId) query.set("folder_id", folderId);
      if (next) query.set("page_token", next);
      const page = await apiGet<Page>(`/connections/onedrive/files?${query}`, { accessToken: await getAccessJwt() });
      setItems(current => next ? [...(current || []), ...page.items] : page.items);
      setCursor(page.next_page_token);
      if (newPath) setPath(newPath);
    } catch (error) { setMessage(error instanceof Error ? error.message : "Could not load OneDrive files."); }
    finally { setBusy(false); }
  }

  async function importSelected() {
    setBusy(true); setMessage("");
    try {
      const accessToken = await getAccessJwt();
      const results: Result[] = [];
      for (const folder of selected.filter(item => item.is_folder)) results.push(await apiPost<Result>("/connections/onedrive/import", { item_ids: [folder.id] }, { accessToken }));
      const files = selected.filter(item => !item.is_folder);
      if (files.length) results.push(await apiPost<Result>("/connections/onedrive/import", { item_ids: files.map(item => item.id) }, { accessToken }));
      const failed = results.flatMap(result => result.failed);
      setMessage(`Imported ${results.reduce((sum, result) => sum + result.imported, 0)}, already saved ${results.reduce((sum, result) => sum + result.skipped, 0)}, failed ${failed.length}.${failed.length ? ` ${failed.map(item => item.reason).join(" ")}` : ""}`);
      if (!failed.length) setSelected([]);
    } catch (error) { setMessage(error instanceof Error ? error.message : "Could not import OneDrive files."); }
    finally { setBusy(false); }
  }

  const current = path[path.length - 1];
  return <div className="mt-5 border-t border-border pt-5"><h3 className="font-semibold">Import from OneDrive</h3><p className="mt-2 text-sm text-muted">Choose files or folders. Folder imports include subfolders, up to 50 files at a time and 25 MB per file.</p>{items === null ? <button type="button" disabled={busy} onClick={() => void load(null)} className="mt-4 rounded-full border border-border px-4 py-2 text-sm font-semibold disabled:opacity-50">Browse OneDrive</button> : <><nav aria-label="OneDrive folders" className="mt-4 flex flex-wrap gap-2 text-sm">{path.map((part, index) => <button type="button" disabled={busy} key={part.id || "root"} className="underline disabled:opacity-50" onClick={() => void load(part.id, undefined, path.slice(0, index + 1))}>{index > 0 && "/ "}{part.name}</button>)}</nav><div className="mt-3 max-h-80 overflow-auto rounded-xl border border-border">{items.length === 0 ? <p className="px-4 py-3 text-sm text-muted">This folder is empty.</p> : items.map(item => <div key={item.id} className="flex items-center gap-3 border-b border-border px-4 py-3 last:border-0"><input aria-label={`Select ${item.name}`} type="checkbox" disabled={busy || (selected.length >= 50 && !selected.some(value => value.id === item.id))} checked={selected.some(value => value.id === item.id)} onChange={event => setSelected(old => event.target.checked ? [...old, item] : old.filter(value => value.id !== item.id))}/>{item.is_folder ? <button type="button" disabled={busy} className="min-w-0 truncate text-left text-sm underline" onClick={() => void load(item.id, undefined, [...path, { id: item.id, name: item.name }])}>📁 {item.name}</button> : <span className="min-w-0 truncate text-sm">{item.name}</span>}</div>)}</div>{cursor && <button type="button" disabled={busy} className="mt-3 text-sm underline" onClick={() => void load(current.id, cursor)}>Load more</button>}</>}{selected.length > 0 && <div className="mt-4"><p className="text-sm text-muted">Selected: {selected.map(item => item.name).join(", ")}</p><button type="button" disabled={busy} onClick={() => void importSelected()} className="mt-3 rounded-full bg-accent px-4 py-2 text-sm font-semibold text-[#111111] disabled:opacity-50">{busy ? "Working…" : `Import selected (${selected.length})`}</button></div>}{message && <p role="status" className="mt-4 text-sm text-muted">{message}</p>}</div>;
}
