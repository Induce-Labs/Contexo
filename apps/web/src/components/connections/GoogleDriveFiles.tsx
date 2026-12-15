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

export function GoogleDriveFiles({ verifying = false }: { verifying?: boolean }) {
  // Google's file picker misbehaves in Brave, so Brave users also get the in-app file list.
  const [isBrave, setIsBrave] = useState(false);
  useEffect(() => {
    const brave = (navigator as Navigator & { brave?: { isBrave: () => Promise<boolean> } }).brave;
    if (brave) void brave.isBrave().then(setIsBrave).catch(() => setIsBrave(false));
  }, []);
  const [selected, setSelected] = useState<PickerDoc[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [accessible, setAccessible] = useState<PickerDoc[] | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);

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
            const combined = [...selected, ...docs.filter(doc => !selected.some(item => item.id === doc.id))];
            if (combined.length > 50) { setMessage("Choose up to 50 files at a time."); return; }
            setSelected(combined); setMessage("");
          } else if (data.action === api.Action.ERROR) setMessage("Google Picker could not open. Check the Google Cloud configuration and browser settings.");
        }).build().setVisible(true);
    } catch (error) { setMessage(error instanceof Error ? error.message : "Could not open Google Picker."); }
    finally { setBusy(false); }
  }

  async function importFiles() {
    setBusy(true); setMessage("");
    try {
      const items = selected.map(item => ({ id: item.id, name: item.name || "", type: (item.mimeType || item.mime_type) === "application/vnd.google-apps.folder" ? "folder" : "file" }));
      await apiPost("/import-jobs", { provider: "google_drive", items }, { accessToken: await getAccessJwt() });
      setSelected([]); setMessage("Import started. You can continue using Contexo.");
      window.dispatchEvent(new Event("contexo-imports-changed"));
    } catch (error) { setMessage(error instanceof Error ? error.message : "Could not start import."); }
    finally { setBusy(false); }
  }

  return <div className="mt-5 border-t border-border pt-5"><h3 className="text-base font-semibold">Import from Google Drive</h3><p className="mt-2 min-h-10 text-sm text-muted">Choose files or folders to save in Contexo. Files can be up to 25 MB.</p><div className="mt-4 flex flex-wrap gap-2"><button type="button" disabled={busy || verifying} onClick={() => void chooseFiles()} className="rounded-full bg-accent px-4 py-2.5 text-sm font-semibold text-[#111111] disabled:opacity-50">Choose Drive files</button>{isBrave && <button type="button" disabled={busy || verifying} onClick={() => void browseFiles()} className="rounded-full border border-border px-4 py-2.5 text-sm font-semibold disabled:opacity-50">Browse accessible files</button>}</div>{accessible && <div className="mt-4"><p className="text-xs text-muted">Select files or folders already accessible to this connection. Folder imports include accessible files in subfolders.</p>{accessible.length ? <div className="mt-2 max-h-60 overflow-auto rounded-xl border border-border">{accessible.map(file => <label key={file.id} className="flex items-center gap-3 border-b border-border px-4 py-2 text-sm last:border-0"><input type="checkbox" checked={selected.some(item => item.id === file.id)} disabled={busy || verifying || (selected.length >= 50 && !selected.some(item => item.id === file.id))} onChange={event => setSelected(current => event.target.checked ? [...current, file] : current.filter(item => item.id !== file.id))} /><span className="truncate">{file.name || "Untitled"}</span></label>)}</div> : <p className="mt-2 text-sm text-muted">No files have been shared with this connection yet.</p>}{cursor && <button type="button" disabled={busy || verifying} className="mt-2 text-sm underline" onClick={() => void browseFiles(cursor)}>Load more</button>}</div>}{selected.length > 0 && <><ul className="mt-4 max-h-60 overflow-auto rounded-xl border border-border">{selected.map(file => <li key={file.id} className="flex items-center justify-between gap-3 border-b border-border px-4 py-2 text-sm last:border-0"><span className="truncate">{file.name || "Selected file"}</span><button type="button" disabled={busy || verifying} aria-label={`Remove ${file.name || "selected file"}`} onClick={() => setSelected(current => current.filter(item => item.id !== file.id))} className="rounded-full px-2 text-lg text-muted hover:text-foreground disabled:opacity-50">×</button></li>)}</ul><button type="button" disabled={busy || verifying} onClick={() => void importFiles()} className="mt-4 rounded-full bg-accent px-4 py-2 text-sm font-semibold text-[#111111] disabled:opacity-50">{busy ? "Importing…" : `Import selected (${selected.length})`}</button></>}{message && <p role="status" className="mt-4 text-sm text-muted">{message}</p>}</div>;
}
