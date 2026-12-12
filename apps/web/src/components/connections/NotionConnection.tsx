"use client";

import { useCallback, useEffect, useState } from "react";
import { apiGet, apiPost } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";

type Status = { connected: boolean; needs_reauthorization: boolean; direct?: boolean; connection_id?: string };
type Choice = { id: string; type: "page" | "database"; title: string; parent_id?: string | null };
type ImportResult = { id: string; ok: boolean; count?: number; warnings?: string[]; error?: string };

export function NotionConnection() {
  const [status, setStatus] = useState<Status | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<Choice[]>([]);
  const [selected, setSelected] = useState<Choice[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [searched, setSearched] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const refresh = useCallback(async () => {
    try { setStatus(await apiGet<Status>("/connections/notion/status", { accessToken: await getAccessJwt() })); }
    catch (error) { setMessage(error instanceof Error ? error.message : "Could not check Notion."); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void Promise.resolve().then(refresh); const focus = () => void refresh(); window.addEventListener("focus", focus); return () => window.removeEventListener("focus", focus); }, [refresh]);
  async function connect() {
    setBusy(true); setMessage("");
    try { const result = await apiPost<{connect_link: string}>("/connections/notion/connect-session", {}, { accessToken: await getAccessJwt() }); window.location.assign(result.connect_link); }
    catch (error) { setMessage(error instanceof Error ? error.message : "Could not connect Notion."); setBusy(false); }
  }
  async function disconnect() {
    if (!status?.connection_id || !window.confirm("Disconnect Notion? Your imported content will be kept.")) return;
    setBusy(true); setMessage("");
    try { await apiPost(`/connections/${status.connection_id}/disconnect`, {}, { accessToken: await getAccessJwt() }); await refresh(); setMessage("Notion disconnected. Your imported content was kept."); }
    catch (error) { setMessage(error instanceof Error ? error.message : "Could not disconnect Notion."); }
    finally { setBusy(false); }
  }
  async function browseNotion() {
    const popup = window.open("", "notion-choose-pages", "popup,width=720,height=820");
    if (!popup) { setMessage("Allow pop-ups for this site to choose pages in Notion."); return; }
    setBusy(true); setMessage("");
    try {
      const result = await apiPost<{connect_link: string}>("/connections/notion/connect-session", {}, { accessToken: await getAccessJwt() });
      popup.location.assign(result.connect_link);
      setMessage("Choose the pages to share in Notion, then close that window. Your accessible pages will appear here for import.");
      const timer = window.setInterval(() => {
        if (popup.closed) { window.clearInterval(timer); setBusy(false); void refresh(); void search(); }
      }, 1000);
    } catch (error) {
      popup.close(); setBusy(false);
      setMessage(error instanceof Error ? error.message : "Could not open Notion.");
    }
  }
  async function search(next?: string) {
    setBusy(true); setMessage("");
    try {
      const params = new URLSearchParams({ query }); if (next) params.set("cursor", next);
      const data = await apiGet<{items: Choice[]; next_cursor: string | null}>(`/connections/notion/items?${params}`, { accessToken: await getAccessJwt() });
      setItems(previous => next ? [...previous, ...data.items.filter(item => !previous.some(old => old.id === item.id && old.type === item.type))] : data.items);
      setCursor(data.next_cursor); setSearched(true);
    } catch (error) { setMessage(error instanceof Error ? error.message : "Could not browse Notion."); }
    finally { setBusy(false); }
  }
  async function importSelected() {
    setBusy(true); setMessage("");
    try {
      const data = await apiPost<{results: ImportResult[]}>("/connections/notion/import", { items: selected.map(({ id, type }) => ({ id, type })) }, { accessToken: await getAccessJwt() });
      const parts = data.results.map(result => { const name = selected.find(item => item.id === result.id)?.title || "Item"; return result.ok ? `${name}: imported ${result.count} page(s). ${(result.warnings || []).join(" ")}` : `${name}: ${result.error}`; });
      setMessage(parts.join(" ")); if (data.results.length > 0 && data.results.every(result => result.ok)) setPickerOpen(false); setSelected(current => current.filter(item => !data.results.some(result => result.id === item.id && result.ok)));
    } catch (error) { setMessage(error instanceof Error ? error.message : "Could not import Notion content."); }
    finally { setBusy(false); }
  }
  return <section className="min-w-0 rounded-[24px] border border-border bg-surface p-6 shadow-[0_8px_30px_rgba(0,0,0,0.03)]">
    <div className="flex items-center justify-between gap-3"><h2 className="text-base font-semibold">Notion</h2><span className="rounded-full bg-accent-soft px-3 py-1 text-xs text-muted">{loading ? "Checking…" : status?.needs_reauthorization ? "Needs attention" : status?.connected ? "Connected" : status ? "Not connected" : "Unavailable"}</span></div>
    <p className="mt-3 text-sm text-muted">{status?.connected ? "Your Notion workspace is connected." : "Connect Notion to import pages and databases."}</p>
    {!loading && status && (!status.connected || status.needs_reauthorization) && <button type="button" disabled={busy} onClick={() => void connect()} className="mt-5 rounded-full bg-accent px-4 py-2.5 text-sm font-semibold text-[#111111] disabled:opacity-50">{busy ? "Opening…" : status.needs_reauthorization ? "Reconnect Notion" : "Connect Notion"}</button>}

    {status?.connected && status.direct && status.connection_id && <button type="button" disabled={busy} onClick={() => void disconnect()} className="mt-4 block text-sm underline disabled:opacity-50">Disconnect Notion</button>}
    {status?.connected && !status.needs_reauthorization && <div className="mt-5 border-t border-border pt-5"><h3 className="font-semibold">Import from Notion</h3><p className="mt-2 text-sm text-muted">Import pages with their child pages, or save a database as an imported folder. Import again to refresh your saved copy.</p>
      <button type="button" disabled={busy} onClick={() => { setPickerOpen(true); void search(); }} className="mt-4 rounded-full bg-accent px-4 py-2.5 text-sm font-semibold text-[#111111] disabled:opacity-50">Choose pages and databases</button>
      {pickerOpen && <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onMouseDown={event => { if (event.target === event.currentTarget && !busy) setPickerOpen(false); }}><div role="dialog" aria-modal="true" aria-labelledby="notion-picker-title" className="w-full max-w-lg rounded-3xl border border-border bg-surface p-6 shadow-2xl"><div className="flex items-center justify-between gap-4"><h3 id="notion-picker-title" className="text-lg font-semibold">Choose from Notion</h3><button type="button" aria-label="Close" disabled={busy} onClick={() => setPickerOpen(false)} className="rounded-full px-3 py-1 text-xl">×</button></div><p className="mt-2 text-sm text-muted">Select shared pages and databases to import. Child pages are included automatically.</p><button type="button" disabled={busy} onClick={() => void browseNotion()} className="mt-3 text-sm underline">Share more pages in Notion</button><form className="mt-4 flex gap-2" onSubmit={event => { event.preventDefault(); void search(); }}><input aria-label="Search Notion pages and databases" className="min-w-0 flex-1 rounded-full border border-border bg-transparent px-4 py-2 text-sm" placeholder="Search pages and databases" value={query} onChange={event => setQuery(event.target.value)} /><button disabled={busy} className="rounded-full border border-border px-4 py-2 text-sm font-semibold disabled:opacity-50">Search shared pages</button></form>
      {searched && <div className="mt-3 max-h-64 space-y-1 overflow-auto">{items.length ? items.filter(item => !item.parent_id || !items.some(parent => parent.id === item.parent_id)).map(item => <label key={`${item.type}-${item.id}`} className="flex cursor-pointer items-center gap-3 rounded-xl px-3 py-2 hover:bg-accent-soft"><input type="checkbox" checked={selected.some(value => value.id === item.id && value.type === item.type)} onChange={event => setSelected(current => event.target.checked ? [...current, item] : current.filter(value => value.id !== item.id || value.type !== item.type))} /><span className="min-w-0 flex-1 truncate text-sm">{item.title}</span><span className="text-xs text-muted">{item.type === "database" ? "Database" : "Page"}</span></label>) : <p className="text-sm text-muted">No accessible pages or databases found. Check which pages you shared with Notion.</p>}</div>}
      {cursor && <button type="button" disabled={busy} onClick={() => void search(cursor)} className="mt-3 text-sm underline">Load more</button>}
      {selected.length > 0 && <button type="button" disabled={busy || selected.length > 50} onClick={() => void importSelected()} className="mt-4 block rounded-full bg-accent px-4 py-2.5 text-sm font-semibold text-[#111111] disabled:opacity-50">{busy ? "Importing…" : `Import selected (${selected.length})`}</button>}
      {selected.length > 50 && <p className="mt-2 text-xs text-muted">Select up to 50 items at a time.</p>}
      {message && <p role="status" className="mt-4 whitespace-pre-wrap text-sm text-muted">{message}</p>}</div></div>}
    </div>}
    {message && !pickerOpen && <div role="status" className="mt-4 rounded-2xl border border-border bg-accent-soft px-4 py-3 text-sm">{message}</div>}
  </section>;
}
