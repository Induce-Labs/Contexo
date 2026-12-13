"use client";

import { useCallback, useEffect, useState } from "react";
import { apiGet, apiPost } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";
import { ConnectionCard, NotionLogo } from "@/components/connections/ConnectionCard";

type Status = { connected: boolean; needs_reauthorization: boolean; direct?: boolean; connection_id?: string };
type Choice = { id: string; type: "page" | "database"; title: string; parent_id?: string | null; include_children?: boolean };
const keyOf = (item: Choice) => `${item.type}:${item.id}`;

let lastNotionStatus: Status | null = null;

export function NotionConnection() {
  const [status, setStatus] = useState<Status | null>(lastNotionStatus);
  const [loading, setLoading] = useState(!lastNotionStatus);
  const [busy, setBusy] = useState(false);
  const [verifying, setVerifying] = useState(!lastNotionStatus);
  const [message, setMessage] = useState("");
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<Choice[]>([]);
  const [selected, setSelected] = useState<Choice[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [searched, setSearched] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [children, setChildren] = useState<Record<string, Choice[] | "loading" | "error">>({});
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const refresh = useCallback(async () => {
    if (!lastNotionStatus) setVerifying(true);
    try { const next = await apiGet<Status>("/connections/notion/status", { accessToken: await getAccessJwt() }); lastNotionStatus = next; setStatus(next); setMessage(current => current.startsWith("Could not verify Notion") ? "" : current); }
    catch (error) { setMessage(error instanceof Error ? `Could not verify Notion: ${error.message}` : "Could not verify Notion."); }
    finally { setLoading(false); setVerifying(false); }
  }, []);
  useEffect(() => { void Promise.resolve().then(refresh); const timer = window.setInterval(() => { if (!document.hidden) void refresh(); }, 60000); return () => window.clearInterval(timer); }, [refresh]);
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
  async function listShared(accessToken: string) {
    const all: Choice[] = [];
    const cursors = new Set<string>();
    let next: string | null = null;
    do {
      const params = new URLSearchParams();
      if (next) params.set("cursor", next);
      const page: {items: Choice[]; next_cursor: string | null} = await apiGet(`/connections/notion/items?${params}`, { accessToken });
      all.push(...page.items);
      next = page.next_cursor;
      if (next && cursors.has(next)) throw new Error("Notion returned an invalid page cursor. Please try again.");
      if (next) cursors.add(next);
      if (cursors.size > 100) throw new Error("Too many shared Notion pages to compare. Choose pages below instead.");
    } while (next);
    return all;
  }
  // One step: whatever the user ticks in Notion's own picker is imported as soon as the window closes.
  async function addFromNotion() {
    const popup = window.open("", "notion-choose-pages", "popup,width=720,height=820");
    if (!popup) { setMessage("Allow pop-ups for this site to choose pages in Notion."); return; }
    setBusy(true); setMessage(""); setPickerOpen(false);
    try {
      const accessToken = await getAccessJwt();
      const [result, before] = await Promise.all([
        apiPost<{connect_link: string}>("/connections/notion/connect-session?popup=true", {}, { accessToken }),
        listShared(accessToken),
      ]);
      popup.location.assign(result.connect_link);
      setMessage("Choose pages in the Notion window. They will be imported when you finish.");
      const known = new Set(before.map(item => `${item.type}:${item.id}`));
      let finished = false;
      const finish = async (ok: boolean) => {
        if (finished) return; finished = true;
        window.clearInterval(timer); window.removeEventListener("message", onAuth);
        // Closing or cancelling the Notion window means the user chose not to import: just reset.
        if (!ok) { setBusy(false); setMessage(""); return; }
        setMessage("Notion access granted. Finding the pages you shared…");
        try {
          const token = await getAccessJwt();
          let fresh: Choice[] = [];
          // Notion's search index can lag a few seconds behind newly shared pages.
          for (let attempt = 0; attempt < 4 && !fresh.length; attempt++) {
            if (attempt) await new Promise(resolve => window.setTimeout(resolve, 2000));
            fresh = (await listShared(token)).filter(item => !known.has(`${item.type}:${item.id}`));
          }
          void refresh();
          const ids = new Set(fresh.map(item => item.id));
          const roots = fresh.filter(item => !item.parent_id || !ids.has(item.parent_id));
          if (!roots.length) { setBusy(false); setPickerOpen(true); void search(); setMessage("No newly shared pages found. Pick from your shared pages below to import or refresh them."); return; }
          if (roots.length > 50) { setBusy(false); setPickerOpen(true); void search(); setMessage("More than 50 new items were shared. Select up to 50 below."); return; }
          await apiPost("/import-jobs", { provider: "notion", items: roots.map(({ id, type, title }) => ({ id, type, name: title })) }, { accessToken: token });
          setMessage(`Importing ${roots.length} ${roots.length === 1 ? "item" : "items"} from Notion, including child pages.`);
          window.dispatchEvent(new Event("contexo-imports-changed"));
        } catch (error) { setMessage(error instanceof Error ? error.message : "Could not import from Notion."); }
        finally { setBusy(false); }
      };
      const onAuth = (event: MessageEvent) => {
        if (event.origin !== window.location.origin || event.source !== popup || event.data?.type !== "contexo-notion-auth") return;
        void finish(event.data.result === "connected");
      };
      // Success always arrives as a message just before the window closes; give it a moment, then treat a closed window as cancelled.
      const timer = window.setInterval(() => { if (popup.closed) { window.clearInterval(timer); window.setTimeout(() => void finish(false), 600); } }, 500);
      window.addEventListener("message", onAuth);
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
  async function toggleExpand(item: Choice) {
    const key = keyOf(item);
    setExpanded(current => { const next = new Set(current); if (next.has(key)) next.delete(key); else next.add(key); return next; });
    if (children[key] && children[key] !== "error") return;
    setChildren(current => ({ ...current, [key]: "loading" }));
    try {
      const params = new URLSearchParams({ id: item.id, type: item.type });
      const data = await apiGet<{items: Choice[]}>(`/connections/notion/children?${params}`, { accessToken: await getAccessJwt() });
      setChildren(current => ({ ...current, [key]: data.items }));
    } catch { setChildren(current => ({ ...current, [key]: "error" })); }
  }
  // Keys of everything already loaded beneath an item, so a whole-item selection replaces picks inside it.
  function loadedDescendants(item: Choice, out = new Set<string>()) {
    const list = children[keyOf(item)];
    if (Array.isArray(list)) for (const child of list) { if (!out.has(keyOf(child))) { out.add(keyOf(child)); loadedDescendants(child, out); } }
    return out;
  }
  const coversChildren = (item: Choice) => item.type === "database" || item.include_children !== false;
  function setChoice(item: Choice, include: boolean | null) {
    setSelected(current => {
      const rest = current.filter(value => keyOf(value) !== keyOf(item));
      if (include === null) return rest;
      const next = { ...item, include_children: include };
      const inside = coversChildren(next) ? loadedDescendants(item) : new Set<string>();
      return [...rest.filter(value => !inside.has(keyOf(value))), next];
    });
  }
  function renderRow(item: Choice, depth: number, covered: boolean): React.ReactNode {
    const key = keyOf(item);
    const choice = selected.find(value => keyOf(value) === key);
    const open = expanded.has(key);
    const list = children[key];
    const label = item.type === "database" ? "Database" : "Page";
    return <div key={key}>
      <div className="flex items-center gap-2 rounded-xl py-1.5 pr-3 hover:bg-accent-soft" style={{ paddingLeft: 4 + depth * 20 }}>
        <button type="button" aria-label={`${open ? "Collapse" : "Expand"} ${item.title}`} aria-expanded={open} onClick={() => void toggleExpand(item)} className="flex h-6 w-6 shrink-0 items-center justify-center rounded text-muted hover:text-foreground">{open ? "▾" : "▸"}</button>
        <label className="flex min-w-0 flex-1 cursor-pointer items-center gap-3"><input type="checkbox" disabled={covered} checked={covered || Boolean(choice)} onChange={event => setChoice(item, event.target.checked ? true : null)} /><span className="min-w-0 flex-1 truncate text-sm">{item.title}</span></label>
        {choice && item.type === "page" && !covered ? <label className="flex shrink-0 items-center gap-1 text-xs text-muted"><input type="checkbox" checked={choice.include_children !== false} onChange={event => setChoice(item, event.target.checked)} />with subpages</label> : <span className="shrink-0 text-xs text-muted">{label}</span>}
      </div>
      {open && <div>{list === "loading" || list === undefined ? <p className="py-1 text-xs text-muted" style={{ paddingLeft: 34 + depth * 20 }}>Loading…</p>
        : list === "error" ? <p className="py-1 text-xs text-muted" style={{ paddingLeft: 34 + depth * 20 }}>Could not load. Collapse and expand to retry.</p>
        : list.length ? list.map(child => renderRow(child, depth + 1, covered || Boolean(choice && coversChildren(choice))))
        : <p className="py-1 text-xs text-muted" style={{ paddingLeft: 34 + depth * 20 }}>{item.type === "database" ? "No entries" : "No subpages"}</p>}</div>}
    </div>;
  }
  async function importSelected() {
    setBusy(true); setMessage("");
    try {
      await apiPost("/import-jobs", { provider: "notion", items: selected.map(({ id, type, title, include_children }) => ({ id, type, name: title, include_children: include_children !== false })) }, { accessToken: await getAccessJwt() });
      setSelected([]); setPickerOpen(false); setMessage("Import started. You can continue using Contexo.");
      window.dispatchEvent(new Event("contexo-imports-changed"));
    } catch (error) { setMessage(error instanceof Error ? error.message : "Could not start import."); }
    finally { setBusy(false); }
  }

  return <ConnectionCard tone="notion" logo={<NotionLogo className="h-full w-full" />}>
    <div className="flex items-center justify-between gap-3"><h2 className="flex items-center gap-2.5 font-display text-xl font-bold"><NotionLogo className="h-6 w-6" />Notion</h2><span className="rounded-full bg-accent-soft px-3 py-1 text-xs text-muted">{loading ? "Loading…" : verifying ? "Verifying…" : status?.needs_reauthorization ? "Needs attention" : status?.connected ? "Connected" : status ? "Not connected" : "Unavailable"}</span></div>
    <p className="mt-3 text-sm text-muted">{verifying ? "Verifying your Notion connection." : status?.connected ? "Your Notion workspace is connected." : "Connect Notion to import pages and databases."}</p>
    {!loading && status && (!status.connected || status.needs_reauthorization) && <button type="button" disabled={busy || verifying} onClick={() => void connect()} className="mt-5 rounded-full bg-accent px-4 py-2.5 text-sm font-semibold text-[#111111] disabled:opacity-50">{busy ? "Opening…" : status.needs_reauthorization ? "Reconnect Notion" : "Connect Notion"}</button>}

    {status?.connected && status.direct && status.connection_id && <button type="button" disabled={busy || verifying} onClick={() => void disconnect()} className="mt-4 block text-sm underline disabled:opacity-50">Disconnect Notion</button>}
    {status?.connected && !status.needs_reauthorization && <div className="mt-5 border-t border-border pt-5"><h3 className="font-semibold">Import from Notion</h3><p className="mt-2 text-sm text-muted">Import pages with their child pages, or save a database as an imported folder. Import again to refresh your saved copy.</p>
      <div className="mt-4 flex flex-wrap gap-2"><button type="button" disabled={busy || verifying} onClick={() => void addFromNotion()} className="rounded-full bg-accent px-4 py-2.5 text-sm font-semibold text-[#111111] disabled:opacity-50">Add pages from Notion</button><button type="button" disabled={busy || verifying} onClick={() => { setPickerOpen(true); void search(); }} className="rounded-full border border-border px-4 py-2.5 text-sm font-semibold disabled:opacity-50">Choose shared pages</button></div><p className="mt-2 text-xs text-muted">Pages you pick in Notion are imported right away. Tip: share a top-level page once and all of its subpages stay available under &ldquo;Choose shared pages&rdquo; without opening Notion again.</p>
      {pickerOpen && <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onMouseDown={event => { if (event.target === event.currentTarget && !busy) setPickerOpen(false); }}><div role="dialog" aria-modal="true" aria-labelledby="notion-picker-title" className="w-full max-w-lg rounded-3xl border border-border bg-surface p-6 shadow-2xl"><div className="flex items-center justify-between gap-4"><h3 id="notion-picker-title" className="text-lg font-semibold">Choose from Notion</h3><button type="button" aria-label="Close" disabled={busy || verifying} onClick={() => setPickerOpen(false)} className="rounded-full px-3 py-1 text-xl">×</button></div><p className="mt-2 text-sm text-muted">Pages already shared with Contexo. Select a whole page or database, or expand it (▸) to pick single pages inside. Untick “with subpages” to import just that page.</p><button type="button" disabled={busy || verifying} onClick={() => void addFromNotion()} className="mt-3 text-sm underline disabled:opacity-50">Add more pages from Notion</button><form className="mt-4 flex gap-2" onSubmit={event => { event.preventDefault(); void search(); }}><input aria-label="Search Notion pages and databases" className="min-w-0 flex-1 rounded-full border border-border bg-transparent px-4 py-2 text-sm" placeholder="Search pages and databases" value={query} onChange={event => setQuery(event.target.value)} /><button disabled={busy || verifying} className="rounded-full border border-border px-4 py-2 text-sm font-semibold disabled:opacity-50">Search shared pages</button></form>
      {searched && <div className="mt-3 max-h-80 overflow-auto">{items.length ? items.filter(item => !item.parent_id || !items.some(parent => parent.id === item.parent_id)).map(item => renderRow(item, 0, false)) : <p className="text-sm text-muted">No accessible pages or databases found. Check which pages you shared with Notion.</p>}</div>}
      {cursor && <button type="button" disabled={busy || verifying} onClick={() => void search(cursor)} className="mt-3 text-sm underline">Load more</button>}
      {selected.length > 0 && <button type="button" disabled={busy || verifying || selected.length > 50} onClick={() => void importSelected()} className="mt-4 block rounded-full bg-accent px-4 py-2.5 text-sm font-semibold text-[#111111] disabled:opacity-50">{busy ? "Importing…" : `Import selected (${selected.length})`}</button>}
      {selected.length > 50 && <p className="mt-2 text-xs text-muted">Select up to 50 items at a time.</p>}
      {message && <p role="status" className="mt-4 whitespace-pre-wrap text-sm text-muted">{message}</p>}</div></div>}
    </div>}
    {message && !pickerOpen && <div role="status" className="mt-4 rounded-2xl border border-border bg-accent-soft px-4 py-3 text-sm">{message}</div>}
  </ConnectionCard>;
}
