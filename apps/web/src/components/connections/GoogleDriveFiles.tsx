"use client";

import { useEffect, useState } from "react";
import { apiGet, apiPost } from "@/lib/api";
import { getAccessJwt } from "@/lib/auth/access-token";

type PickerDoc = { id: string; name?: string; mimeType?: string; mime_type?: string };
type PickerData = { action: string; docs?: PickerDoc[] };
type View = { setIncludeFolders(value: boolean): View; setSelectFolderEnabled(value: boolean): View; setEnableDrives(value: boolean): View; setLabel(value: string): View };
type Builder = { addView(view: View): Builder; enableFeature(feature: string): Builder; setOAuthToken(token: string): Builder; setDeveloperKey(key: string): Builder; setAppId(id: string): Builder; setCallback(callback: (data: PickerData) => void): Builder; build(): { setVisible(value: boolean): void } };
type PickerApi = { ViewId: { DOCS: string }; Feature: { MULTISELECT_ENABLED: string }; Action: { PICKED: string; ERROR: string }; DocsView: new (id: string) => View; PickerBuilder: new () => Builder };
type GoogleWindow = Window & { gapi?: { load(name: string, options: { callback: () => void; onerror: () => void; ontimeout: () => void; timeout: number }): void }; google?: { picker?: PickerApi } };
type ImportResult = { imported: number; skipped: number; failed: { id: string; reason: string }[] };

async function loadPicker(): Promise<PickerApi> {
  const google = window as GoogleWindow;
  if (!google.gapi) await new Promise<void>((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "https://apis.google.com/js/api.js";
    script.onload = () => resolve();
    script.onerror = () => { script.remove(); reject(new Error("Could not load Google Picker. Check your browser settings.")); };
    document.head.appendChild(script);
  });
  if (!google.google?.picker) await new Promise<void>((resolve, reject) => google.gapi!.load("picker", { callback: resolve, onerror: () => reject(new Error("Google Picker could not load.")), ontimeout: () => reject(new Error("Google Picker timed out.")), timeout: 15000 }));
  if (!google.google?.picker) throw new Error("Google Picker is unavailable.");
  return google.google.picker;
}

export function GoogleDriveFiles() {
  const [selected, setSelected] = useState<PickerDoc[]>([]);
  const [busy, setBusy] = useState(false);
  const [importing, setImporting] = useState(false);
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [message, setMessage] = useState("");
  const [accessible, setAccessible] = useState<PickerDoc[] | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);

  useEffect(() => {
    if (!importing) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [importing]);

  async function browseFiles(next?: string) {
    setBusy(true); setMessage("");
    try {
      const query = next ? `?page_token=${encodeURIComponent(next)}` : "";
      const page = await apiGet<{ items: PickerDoc[]; next_page_token: string | null }>(`/connections/google-drive/files${query}`, { accessToken: await getAccessJwt() });
      setAccessible(current => next ? [...(current || []), ...page.items] : page.items);
      setCursor(page.next_page_token);
    } catch (error) { setMessage(error instanceof Error ? error.message : "Could not load accessible files."); }
    finally { setBusy(false); }
  }

  async function chooseFiles() {
    setBusy(true); setMessage("");
    try {
      const key = process.env.NEXT_PUBLIC_GOOGLE_PICKER_API_KEY;
      if (!key) throw new Error("Google Picker needs a browser API key.");
      const api = await loadPicker();
      const result = await apiPost<{ access_token: string; project_number: string }>("/connections/google-drive/picker-token", {}, { accessToken: await getAccessJwt() });
      const view = (shared: boolean) => new api.DocsView(api.ViewId.DOCS).setIncludeFolders(true).setSelectFolderEnabled(true).setEnableDrives(shared).setLabel(shared ? "Shared drives" : "My Drive");
      new api.PickerBuilder().addView(view(false)).addView(view(true)).enableFeature(api.Feature.MULTISELECT_ENABLED)
        .setOAuthToken(result.access_token).setDeveloperKey(key).setAppId(result.project_number).setCallback(data => {
          if (data.action === api.Action.PICKED && data.docs) {
            const docs = data.docs.filter(doc => typeof doc.id === "string");
            if (docs.length > 50) { setMessage("Choose up to 50 files at a time."); return; }
            setSelected(docs); setMessage("");
          } else if (data.action === api.Action.ERROR) setMessage("Google Picker could not open. Check the Google Cloud configuration and browser settings.");
        }).build().setVisible(true);
    } catch (error) { setMessage(error instanceof Error ? error.message : "Could not open Google Picker."); }
    finally { setBusy(false); }
  }

  async function importFiles() {
    setBusy(true); setImporting(true); setProgress(null); setMessage("");
    try {
      const accessToken = await getAccessJwt();
      const folderType = "application/vnd.google-apps.folder";
      const folders = selected.filter(item => (item.mimeType || item.mime_type) === folderType);
      const files = selected.filter(item => (item.mimeType || item.mime_type) !== folderType);
      const results: ImportResult[] = [];
      const groups: { folderId?: string; ids: string[] }[] = [];
      for (const folder of folders) {
        const expanded = await apiPost<{items: PickerDoc[]}>("/connections/google-drive/expand-folders", { folder_ids: [folder.id] }, { accessToken });
        groups.push({ folderId: folder.id, ids: expanded.items.map(item => item.id) });
      }
      if (files.length) groups.push({ ids: files.map(item => item.id) });
      const total = groups.reduce((sum, group) => sum + group.ids.length, 0);
      let done = 0;
      setProgress({ done, total });
      for (const group of groups) {
        const batches = group.ids.length ? Array.from({ length: Math.ceil(group.ids.length / 4) }, (_, index) => group.ids.slice(index * 4, index * 4 + 4)) : [[]];
        for (const batch of batches) {
          results.push(await apiPost<ImportResult>("/connections/google-drive/import", { folder_id: group.folderId, file_ids: batch }, { accessToken }));
          done += batch.length;
          setProgress({ done, total });
        }
      }
      const failed = results.flatMap(result => result.failed);
      setMessage(`Imported ${results.reduce((sum, result) => sum + result.imported, 0)}, already saved ${results.reduce((sum, result) => sum + result.skipped, 0)}, failed ${failed.length}.${failed.length ? ` ${failed.map(item => item.reason).join(" ")}` : ""}${folders.length ? " Only files accessible to this connection were included; some Google permissions require selecting files individually." : ""}`);
      if (!failed.length) setSelected([]);
    } catch (error) { setMessage(error instanceof Error ? error.message : "Could not import files."); }
    finally { setBusy(false); setImporting(false); }
  }

  return <section className="mt-6 max-w-lg rounded-[24px] border border-border bg-surface p-6"><h2 className="text-base font-semibold">Import from Google Drive</h2><p className="mt-3 text-sm text-muted">Choose files or folders to save in Contexo. Files can be up to 25 MB.</p><div className="flex flex-wrap gap-2"><button type="button" disabled={busy} onClick={() => void chooseFiles()} className="mt-4 rounded-full border border-border px-4 py-2 text-sm font-semibold disabled:opacity-50">Choose Drive files</button><button type="button" disabled={busy} onClick={() => void browseFiles()} className="mt-4 rounded-full border border-border px-4 py-2 text-sm font-semibold disabled:opacity-50">Browse accessible files</button></div>{accessible && <div className="mt-4"><p className="text-xs text-muted">Select files or folders already accessible to this connection. Folder imports include accessible files in subfolders.</p>{accessible.length ? <div className="mt-2 max-h-60 overflow-auto rounded-xl border border-border">{accessible.map(file => <label key={file.id} className="flex items-center gap-3 border-b border-border px-4 py-2 text-sm last:border-0"><input type="checkbox" checked={selected.some(item => item.id === file.id)} disabled={busy || (selected.length >= 50 && !selected.some(item => item.id === file.id))} onChange={event => setSelected(current => event.target.checked ? [...current, file] : current.filter(item => item.id !== file.id))} /><span className="truncate">{file.name || "Untitled"}</span></label>)}</div> : <p className="mt-2 text-sm text-muted">No files have been shared with this connection yet.</p>}{cursor && <button type="button" disabled={busy} className="mt-2 text-sm underline" onClick={() => void browseFiles(cursor)}>Load more</button>}</div>}{selected.length > 0 && <><ul className="mt-4 max-h-60 overflow-auto rounded-xl border border-border">{selected.map(file => <li key={file.id} className="flex items-center justify-between gap-3 border-b border-border px-4 py-2 text-sm last:border-0"><span className="truncate">{file.name || "Selected file"}</span><button type="button" disabled={busy} aria-label={`Remove ${file.name || "selected file"}`} onClick={() => setSelected(current => current.filter(item => item.id !== file.id))} className="rounded-full px-2 text-lg text-muted hover:text-foreground disabled:opacity-50">×</button></li>)}</ul><button type="button" disabled={busy} onClick={() => void importFiles()} className="mt-4 rounded-full bg-accent px-4 py-2 text-sm font-semibold text-[#111111] disabled:opacity-50">{busy ? "Importing…" : `Import selected (${selected.length})`}</button></>}{importing && <div className="mt-4" role="status"><p className="mb-2 text-sm text-muted">{progress ? `Processed ${progress.done} of ${progress.total} files` : "Finding files…"}</p><progress aria-label="Import progress" className="h-2 w-full accent-current" {...(progress && progress.total > 0 ? { value: progress.done, max: progress.total } : {})} /></div>}{message && <p role="status" className="mt-4 text-sm text-muted">{message}</p>}</section>;
}
